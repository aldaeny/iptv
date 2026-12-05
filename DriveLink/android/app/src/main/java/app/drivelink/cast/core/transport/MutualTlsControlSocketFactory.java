package app.drivelink.cast.core.transport;

import androidx.annotation.RequiresApi;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.Principal;
import java.security.PrivateKey;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.net.ssl.KeyManager;
import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLEngine;
import javax.net.ssl.SSLParameters;
import javax.net.ssl.SSLSession;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.TrustManagerFactory;
import javax.net.ssl.X509ExtendedKeyManager;
import javax.net.ssl.X509ExtendedTrustManager;
import javax.net.ssl.X509KeyManager;

/**
 * Opt-in control transport for already-provisioned identities. This is NOT an
 * enrollment mechanism: both the CA and receiver pin must come from a verified,
 * revocable pairing record. The existing legacy UI does not provision one yet.
 * A failure always closes the socket and never retries using plaintext.
 */
public final class MutualTlsControlSocketFactory {
    public static final String ALPN = "drivelink-mtls/1";
    private final X509KeyManager keyManager;
    private final X509ExtendedTrustManager trustManager;
    private final String identityAlias;
    private final byte[] receiverPin;
    private final String serverName;
    private final long trustExpiresAtMillis;

    /** Private key and its issued client certificate chain must be in AndroidKeyStore. */
    public static MutualTlsControlSocketFactory fromAndroidKeystore(
            String alias, X509Certificate receiverCa, byte[] receiverSpkiSha256,
            String serverName, long trustExpiresAtMillis) throws GeneralSecurityException, IOException {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        PrivateKey key = (PrivateKey) store.getKey(alias, null);
        if (key == null || key.getEncoded() != null) {
            throw new GeneralSecurityException("non-exportable Android Keystore identity required");
        }
        return new MutualTlsControlSocketFactory(store, alias, receiverCa, receiverSpkiSha256,
                serverName, trustExpiresAtMillis);
    }

    // Package-private injection supports JVM tests with ephemeral identities;
    // the application's public entry point above requires AndroidKeyStore.
    MutualTlsControlSocketFactory(KeyStore identityStore, String alias, X509Certificate receiverCa,
            byte[] receiverSpkiSha256, String serverName, long trustExpiresAtMillis)
            throws GeneralSecurityException, IOException {
        if (alias == null || alias.isEmpty() || receiverCa == null || receiverSpkiSha256 == null ||
                receiverSpkiSha256.length != 32 || serverName == null || serverName.isEmpty() ||
                trustExpiresAtMillis <= System.currentTimeMillis()) {
            throw new GeneralSecurityException("missing or expired peer trust");
        }
        if (!identityStore.isKeyEntry(alias) || identityStore.getCertificateChain(alias) == null) {
            throw new GeneralSecurityException("provisioned client identity and certificate chain required");
        }
        if (receiverCa.getBasicConstraints() < 0) throw new GeneralSecurityException("receiver trust anchor is not a CA");
        receiverCa.checkValidity();
        KeyManagerFactory keys = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
        keys.init(identityStore, null);
        X509KeyManager keyManager = null;
        for (KeyManager manager : keys.getKeyManagers()) {
            if (manager instanceof X509KeyManager) { keyManager = (X509KeyManager) manager; break; }
        }
        if (keyManager == null || keyManager.getPrivateKey(alias) == null ||
                keyManager.getCertificateChain(alias) == null) {
            throw new GeneralSecurityException("TLS client identity is unavailable");
        }
        for (X509Certificate cert : keyManager.getCertificateChain(alias)) cert.checkValidity();
        KeyStore roots = KeyStore.getInstance(KeyStore.getDefaultType());
        roots.load(null);
        roots.setCertificateEntry("receiver-ca", receiverCa);
        TrustManagerFactory trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        trust.init(roots);
        X509ExtendedTrustManager delegate = null;
        for (TrustManager manager : trust.getTrustManagers()) {
            if (manager instanceof X509ExtendedTrustManager) { delegate = (X509ExtendedTrustManager) manager; break; }
        }
        if (delegate == null) throw new GeneralSecurityException("extended PKIX trust manager required");
        this.serverName = serverName;
        this.trustExpiresAtMillis = trustExpiresAtMillis;
        this.keyManager = keyManager;
        this.trustManager = delegate;
        this.identityAlias = alias;
        this.receiverPin = receiverSpkiSha256.clone();
        // Fail before opening the socket if this provider cannot support TLS 1.3.
        SSLContext.getInstance("TLSv1.3");
    }

    public boolean isTrustValid() {
        return System.currentTimeMillis() < trustExpiresAtMillis;
    }

    @RequiresApi(29)
    public Socket connect(String host, int port, int timeoutMillis) throws IOException {
        if (!isTrustValid()) throw new IOException("receiver trust expired");
        Socket raw = new Socket();
        HandshakeTrace trace = new HandshakeTrace();
        try {
            raw.connect(new InetSocketAddress(host, port), timeoutMillis);
            raw.setTcpNoDelay(true);
            raw.setSoTimeout(timeoutMillis);
            // A new context prevents cached TLS sessions from bypassing a fresh
            // certificate and pin check when this factory is reused.
            SSLContext freshContext;
            try {
                freshContext = SSLContext.getInstance("TLSv1.3");
                freshContext.init(new KeyManager[]{new AliasKeyManager(keyManager, identityAlias, trace)},
                        new TrustManager[]{new PinnedTrustManager(trustManager, receiverPin, trustExpiresAtMillis, trace)}, null);
            } catch (GeneralSecurityException error) {
                throw new IOException("TLS 1.3 configuration unavailable", error);
            }
            SSLSocket socket = (SSLSocket) freshContext.getSocketFactory().createSocket(raw, serverName, port, true);
            socket.setEnabledProtocols(new String[]{"TLSv1.3"});
            SSLParameters parameters = socket.getSSLParameters();
            parameters.setEndpointIdentificationAlgorithm("HTTPS");
            parameters.setApplicationProtocols(new String[]{ALPN});
            socket.setSSLParameters(parameters);
            socket.startHandshake();
            SSLSession session = socket.getSession();
            if (!"TLSv1.3".equals(session.getProtocol()) || !ALPN.equals(socket.getApplicationProtocol()) ||
                    System.currentTimeMillis() >= trustExpiresAtMillis) {
                throw new IOException("TLS policy or peer trust failed");
            }
            return socket;
        } catch (IOException | RuntimeException | LinkageError error) {
            try { raw.close(); } catch (IOException ignored) { }
            error.addSuppressed(new IOException("TLS diagnostic flags: serverCheck=" + trace.serverCheck.get()
                    + ", serverAccepted=" + trace.serverAccepted.get()
                    + ", clientChoice=" + trace.clientChoice.get()
                    + ", clientSelected=" + trace.clientSelected.get()));
            throw error;
        }
    }

    // Diagnostic flags only: never records host, certificate, pin or key data.
    private static final class HandshakeTrace {
        final AtomicBoolean serverCheck = new AtomicBoolean();
        final AtomicBoolean serverAccepted = new AtomicBoolean();
        final AtomicBoolean clientChoice = new AtomicBoolean();
        final AtomicBoolean clientSelected = new AtomicBoolean();
    }

    private static final class PinnedTrustManager extends X509ExtendedTrustManager {
        private final X509ExtendedTrustManager delegate;
        private final byte[] pin;
        private final long expires;
        private final HandshakeTrace trace;
        PinnedTrustManager(X509ExtendedTrustManager delegate, byte[] pin, long expires, HandshakeTrace trace) {
            this.delegate = delegate; this.pin = pin; this.expires = expires; this.trace = trace;
        }
        private void pin(X509Certificate[] chain) throws CertificateException {
            if (System.currentTimeMillis() >= expires || chain == null || chain.length == 0)
                throw new CertificateException("expired or missing receiver trust");
            try {
                byte[] actual = MessageDigest.getInstance("SHA-256").digest(chain[0].getPublicKey().getEncoded());
                if (!MessageDigest.isEqual(pin, actual)) throw new CertificateException("receiver identity mismatch");
            } catch (GeneralSecurityException e) { throw new CertificateException(e); }
        }
        @Override public void checkServerTrusted(X509Certificate[] c, String a, Socket s) throws CertificateException {
            trace.serverCheck.set(true); delegate.checkServerTrusted(c, a, s); pin(c); trace.serverAccepted.set(true);
        }
        @Override public void checkServerTrusted(X509Certificate[] c, String a, SSLEngine e) throws CertificateException {
            trace.serverCheck.set(true); delegate.checkServerTrusted(c, a, e); pin(c); trace.serverAccepted.set(true);
        }
        @Override public void checkServerTrusted(X509Certificate[] c, String a) throws CertificateException {
            trace.serverCheck.set(true); delegate.checkServerTrusted(c, a); pin(c); trace.serverAccepted.set(true);
        }
        @Override public void checkClientTrusted(X509Certificate[] c, String a, Socket s) throws CertificateException { delegate.checkClientTrusted(c, a, s); }
        @Override public void checkClientTrusted(X509Certificate[] c, String a, SSLEngine e) throws CertificateException { delegate.checkClientTrusted(c, a, e); }
        @Override public void checkClientTrusted(X509Certificate[] c, String a) throws CertificateException { delegate.checkClientTrusted(c, a); }
        @Override public X509Certificate[] getAcceptedIssuers() { return delegate.getAcceptedIssuers(); }
    }

    private static final class AliasKeyManager extends X509ExtendedKeyManager {
        private final X509KeyManager delegate;
        private final String alias;
        private final HandshakeTrace trace;
        AliasKeyManager(X509KeyManager delegate, String alias, HandshakeTrace trace) { this.delegate = delegate; this.alias = alias; this.trace = trace; }
        private String find(String[] types, Principal[] issuers) {
            trace.clientChoice.set(true);
            for (String type : types) {
                String[] aliases = delegate.getClientAliases(type, issuers);
                if (aliases != null) for (String candidate : aliases) if (alias.equals(candidate)) { trace.clientSelected.set(true); return alias; }
            }
            return null;
        }
        @Override public String chooseClientAlias(String[] t, Principal[] i, Socket s) { return find(t, i); }
        @Override public String chooseEngineClientAlias(String[] t, Principal[] i, SSLEngine e) { return find(t, i); }
        @Override public String[] getClientAliases(String t, Principal[] i) { return find(new String[]{t}, i) == null ? null : new String[]{alias}; }
        @Override public X509Certificate[] getCertificateChain(String a) { return alias.equals(a) ? delegate.getCertificateChain(a) : null; }
        @Override public PrivateKey getPrivateKey(String a) { return alias.equals(a) ? delegate.getPrivateKey(a) : null; }
        @Override public String[] getServerAliases(String t, Principal[] i) { return null; }
        @Override public String chooseServerAlias(String t, Principal[] i, Socket s) { return null; }
    }
}
