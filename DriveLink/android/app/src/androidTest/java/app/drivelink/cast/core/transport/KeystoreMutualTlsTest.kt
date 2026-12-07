package app.drivelink.cast.core.transport

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.Signature
import java.security.cert.X509Certificate
import java.security.spec.ECGenParameterSpec
import java.util.UUID
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Real AndroidKeyStore checks; this does not yet provision a CA-issued chain. */
@RunWith(AndroidJUnit4::class)
class KeystoreMutualTlsTest {
    @Test fun nonExportableKeySignsAndUnprovisionedTrustFailsClosed() {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val alias = "drivelink.instrumentation.${UUID.randomUUID()}"
        try {
            val generator = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
            generator.initialize(
                KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY)
                    .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                    .setDigests(KeyProperties.DIGEST_SHA256)
                    .build()
            )
            val pair = generator.generateKeyPair()
            assertNull(pair.private.encoded)
            val message = "DriveLink instrumentation".toByteArray()
            val signature = Signature.getInstance("SHA256withECDSA").run {
                initSign(pair.private); update(message); sign()
            }
            assertTrue(Signature.getInstance("SHA256withECDSA").run {
                initVerify(pair.public); update(message); verify(signature)
            })
            val unprovisionedCertificate = store.getCertificate(alias) as X509Certificate
            assertNotNull(unprovisionedCertificate)
            // A self-signed Android identity is not a receiver CA. The
            // transport must not treat it, an expired record or a missing
            // identity as a trusted receiver.
            assertFalse(runCatching {
                MutualTlsControlSocketFactory.fromAndroidKeystore(
                    alias, unprovisionedCertificate, ByteArray(32), "receiver.invalid",
                    System.currentTimeMillis() + 60_000
                )
            }.isSuccess)
            assertFalse(runCatching {
                MutualTlsControlSocketFactory.fromAndroidKeystore(
                    "missing.$alias", unprovisionedCertificate, ByteArray(32), "receiver.invalid",
                    System.currentTimeMillis() + 60_000
                )
            }.isSuccess)
        } finally {
            store.deleteEntry(alias)
        }
    }
}
