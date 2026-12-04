package app.drivelink.cast.core.transport;

// Invoked by the Go integration test on a JVM; it is not an Android
// instrumentation test. All test identities arrive over stdin and are held in
// memory. No private key is checked into Git or written to disk.
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.Socket;
import java.security.KeyFactory;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Base64;

public final class MutualTlsInteropHarness {
    public static void main(String[] args) throws Exception {
        BufferedReader input = new BufferedReader(new InputStreamReader(System.in));
        Base64.Decoder decoder = Base64.getDecoder();
        byte[] keyBytes = decoder.decode(input.readLine());
        byte[] clientBytes = decoder.decode(input.readLine());
        byte[] caBytes = decoder.decode(input.readLine());
        byte[] pin = decoder.decode(input.readLine());
        String name = input.readLine();
        long expiry = Long.parseLong(input.readLine());
        CertificateFactory certs = CertificateFactory.getInstance("X.509");
        X509Certificate client = (X509Certificate) certs.generateCertificate(new java.io.ByteArrayInputStream(clientBytes));
        X509Certificate ca = (X509Certificate) certs.generateCertificate(new java.io.ByteArrayInputStream(caBytes));
        PrivateKey key = KeyFactory.getInstance("EC").generatePrivate(new PKCS8EncodedKeySpec(keyBytes));
        KeyStore identities = KeyStore.getInstance("PKCS12");
        identities.load(null, null);
        identities.setKeyEntry("test-client", key, null, new Certificate[]{client, ca});
        MutualTlsControlSocketFactory factory = new MutualTlsControlSocketFactory(
                identities, "test-client", ca, pin, name, expiry);
        try (Socket socket = factory.connect("127.0.0.1", Integer.parseInt(args[0]), 5000)) {
            socket.getOutputStream().write(42);
            if (socket.getInputStream().read() != 43) throw new IllegalStateException("bad reply");
        }
        System.out.println("mTLS application exchange completed");
    }
}
