package app.drivelink.cast.core.transport

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.ByteArrayInputStream
import java.io.IOException
import java.net.Socket
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.cert.Certificate
import java.security.cert.CertificateFactory
import java.security.cert.X509Certificate
import java.security.spec.ECGenParameterSpec
import java.util.UUID
import org.json.JSONObject
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith

/** Test-only loopback Go CA supplies independently generated certificates.
 * Its unauthenticated enrollment is confined to CI and MUST NOT be reused in production. */
@RunWith(AndroidJUnit4::class)
class AndroidGoMutualTlsTest {
    private data class Issued(val ca: X509Certificate, val client: X509Certificate, val receiverPin: ByteArray)

    private fun issue(publicKey: ByteArray): Issued {
        Socket("127.0.0.1", 48000).use { socket ->
            socket.soTimeout = 5000
            val request = Base64.encodeToString(publicKey, Base64.NO_WRAP) + "\n"
            socket.getOutputStream().write(request.toByteArray(Charsets.US_ASCII))
            val json = JSONObject(socket.getInputStream().bufferedReader().readLine() ?: error("fixture closed"))
            fun bytes(name: String) = Base64.decode(json.getString(name), Base64.DEFAULT)
            val factory = CertificateFactory.getInstance("X.509")
            fun cert(name: String) = factory.generateCertificate(ByteArrayInputStream(bytes(name))) as X509Certificate
            return Issued(cert("ca"), cert("client"), bytes("pin"))
        }
    }

    private fun createIdentity(alias: String, store: KeyStore): Issued {
        val generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
        generator.initialize(
            KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY)
                .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256)
                .build()
        )
        val pair = generator.generateKeyPair()
        assertNull("private key must be non-exportable", pair.private.encoded)
        val issued = issue(pair.public.encoded)
        store.setKeyEntry(alias, pair.private, null, arrayOf<Certificate>(issued.client, issued.ca))
        return issued
    }

    private fun exchange(factory: MutualTlsControlSocketFactory, port: Int) {
        factory.connect("127.0.0.1", port, 5000).use { socket ->
            socket.soTimeout = 5000
            socket.getOutputStream().write(42)
            if (socket.getInputStream().read() != 43) throw IOException("fixture did not accept session")
        }
    }

    @Test fun keystoreClientAuthenticatesGoAndRejectsFakePeers() {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val alias = "drivelink.mtls.test.${UUID.randomUUID()}"
        val rogueAlias = "drivelink.mtls.rogue.${UUID.randomUUID()}"
        try {
            val issued = createIdentity(alias, store)
            val expiry = System.currentTimeMillis() + 60_000
            val trusted = MutualTlsControlSocketFactory.fromAndroidKeystore(
                alias, issued.ca, issued.receiverPin, "drivelink.local", expiry
            )
            repeat(5) {
                try {
                    exchange(trusted, 48001)
                } catch (error: Exception) {
                    throw AssertionError("trusted Android-Go TLS connection failed on attempt $it", error)
                }
                assertFalse("same-CA fake receiver accepted on attempt $it", runCatching { exchange(trusted, 48002) }.isSuccess)
            }
            val rogue = createIdentity(rogueAlias, store)
            val untrusted = MutualTlsControlSocketFactory.fromAndroidKeystore(
                rogueAlias, rogue.ca, rogue.receiverPin, "drivelink.local", expiry
            )
            repeat(5) { assertFalse("fake sender accepted on attempt $it", runCatching { exchange(untrusted, 48001) }.isSuccess) }
            val wrongName = MutualTlsControlSocketFactory.fromAndroidKeystore(
                alias, issued.ca, issued.receiverPin, "wrong.local", expiry
            )
            assertFalse("incorrect server hostname accepted", runCatching { exchange(wrongName, 48001) }.isSuccess)
            assertFalse("expired trust accepted", runCatching {
                MutualTlsControlSocketFactory.fromAndroidKeystore(
                    alias, issued.ca, issued.receiverPin, "drivelink.local", System.currentTimeMillis() - 1
                )
            }.isSuccess)
        } finally {
            store.deleteEntry(alias)
            store.deleteEntry(rogueAlias)
        }
    }
}
