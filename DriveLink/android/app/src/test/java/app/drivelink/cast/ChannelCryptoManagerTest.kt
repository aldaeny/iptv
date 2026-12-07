package app.drivelink.cast

import app.drivelink.cast.core.security.ChannelCryptoManager
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test
import java.security.SecureRandom

class ChannelCryptoManagerTest {

    @Test
    fun `ecdh key exchange produces matching session keys and decrypts payload`() {
        val phoneCrypto = ChannelCryptoManager()
        val bydScreenCrypto = ChannelCryptoManager()

        val phonePub = phoneCrypto.generateEphemeralKeyPair()
        val bydPub = bydScreenCrypto.generateEphemeralKeyPair()

        val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
        phoneCrypto.deriveSessionKey(bydPub, salt)
        bydScreenCrypto.deriveSessionKey(phonePub, salt)

        assertEquals(phoneCrypto.sessionFingerprint, bydScreenCrypto.sessionFingerprint)

        val aadHeader = ByteArray(16) { it.toByte() }
        val secretFrame = "BYD-NALU-FRAME-DATA".toByteArray()
        val encrypted = phoneCrypto.encrypt(secretFrame, aadHeader)
        val decrypted = bydScreenCrypto.decrypt(encrypted, aadHeader)

        assertArrayEquals(secretFrame, decrypted)

        // Empty control frames (e.g. KEYFRAME_REQUEST, SESSION_STOP) are 28 bytes (12B nonce + 16B tag)
        val emptyEncrypted = phoneCrypto.encrypt(ByteArray(0), aadHeader)
        assertEquals(28, emptyEncrypted.size)
        val emptyDecrypted = bydScreenCrypto.decrypt(emptyEncrypted, aadHeader)
        assertEquals(0, emptyDecrypted.size)
    }

    @Test
    fun `old ciphertext and tampered headers fail after a fresh handshake`() {
        val sender = ChannelCryptoManager()
        val receiver = ChannelCryptoManager()
        fun handshake() {
            val a = sender.generateEphemeralKeyPair()
            val b = receiver.generateEphemeralKeyPair()
            val salt = ByteArray(16).also { SecureRandom().nextBytes(it) }
            sender.deriveSessionKey(b, salt)
            receiver.deriveSessionKey(a, salt)
        }
        handshake()
        val aad = ByteArray(16) { it.toByte() }
        val oldFrame = sender.encrypt("sensitive media".toByteArray(), aad)
        val tampered = aad.clone().also { it[3] = (it[3].toInt() xor 1).toByte() }
        org.junit.Assert.assertThrows(Exception::class.java) { receiver.decrypt(oldFrame, tampered) }
        sender.reset()
        receiver.reset()
        org.junit.Assert.assertThrows(Exception::class.java) { receiver.decrypt(oldFrame, aad) }
        handshake()
        org.junit.Assert.assertThrows(Exception::class.java) { receiver.decrypt(oldFrame, aad) }
        val fresh = sender.encrypt("new session".toByteArray(), aad)
        assertArrayEquals("new session".toByteArray(), receiver.decrypt(fresh, aad))
    }
}
