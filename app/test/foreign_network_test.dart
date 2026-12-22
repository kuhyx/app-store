// A network that answers in the shelf's place with its own certificate (real TLS on localhost).
import 'dart:io';

import 'package:app_store/store/client.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('names who answered and what to do, and sends nothing', () async {
    final dir = Directory.systemTemp.createTempSync('cert');
    addTearDown(() => dir.deleteSync(recursive: true));
    final made = Process.runSync('openssl', [
      ...['req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/C=FR/O=Cafe Guest/CN=gateway'],
      ...['-keyout', '${dir.path}/key.pem', '-out', '${dir.path}/cert.pem'],
    ]);
    expect(made.exitCode, 0, reason: '${made.stderr}');
    final tls = SecurityContext()
      ..useCertificateChain('${dir.path}/cert.pem')
      ..usePrivateKey('${dir.path}/key.pem');
    final server = await HttpServer.bindSecure('localhost', 0, tls);
    addTearDown(() => server.close(force: true));
    var requests = 0;
    server.listen((r) {
      requests++;
      r.response.close();
    }, onError: (_) {});

    final settings = ShelfSettings(url: 'https://localhost:${server.port}/apps/', user: 'u', password: 'p');
    // The test binding fakes HttpClient; this needs the real one.
    final said = await HttpOverrides.runWithHttpOverrides(() async {
      try {
        await ShelfClient(settings).fetch();
      } on ShelfError catch (e) {
        return e.message;
      }
    }, _RealHttp());
    expect(said, contains('Turn Wi-Fi off'));
    expect(said, contains('"Cafe Guest"'));
    expect(requests, 0);
  });

  test("the shelf's own certificate, or none seen, keeps the raw error", () {
    expect(foreignNetwork("/C=US/O=Let's Encrypt/CN=YE2"), isNull);
    expect(foreignNetwork(null), isNull);
  });
}

class _RealHttp extends HttpOverrides {}
