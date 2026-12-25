import 'dart:async';
import 'dart:io';

import 'package:app_store/store/client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  const whole = 'abcdefghij';
  late Directory dir;
  final ranges = <String?>[];

  setUp(() async {
    ranges.clear();
    dir = await Directory.systemTemp.createTemp('resume');
  });
  tearDown(() => dir.deleteSync(recursive: true));

  /// Downloads from a shelf whose connections end as `cuts` say: after so many bytes, or never (null).
  Future<String> load(List<int?> cuts, {bool knowsRanges = true, bool silent = false}) async {
    final left = [...cuts];
    final mock = MockClient.streaming((req, _) async {
      final range = req.headers['range'];
      ranges.add(range);
      final from = range == null || !knowsRanges ? 0 : int.parse(range.substring(6, range.length - 1));
      final body = whole.substring(from).codeUnits;
      final cut = left.isEmpty ? null : left.removeAt(0);
      final out = StreamController<List<int>>();
      out.add(body.sublist(0, cut));
      if (cut != null && !silent) out.addError(const HttpException('Connection closed while receiving data'));
      if (cut == null || !silent) unawaited(out.close());
      return http.StreamedResponse(out.stream, from > 0 ? 206 : 200, contentLength: body.length);
    });
    const settings = ShelfSettings(url: 'https://shelf.test/', user: '', password: '');
    final client = ShelfClient(settings, client: mock, pause: Duration.zero, silence: const Duration(milliseconds: 50));
    final seen = <double>[];
    final file = await client.download('p/p.apk', whole.length, dir, seen.add);
    expect(seen.last, 1);
    return file.readAsStringSync();
  }

  test('a connection that breaks is taken up where it stopped', () async {
    expect(await load([4, 3]), whole);
    expect(ranges, [null, 'bytes=4-', 'bytes=7-']);
  });

  test('a connection that goes silent is taken up too', () async {
    expect(await load([4], silent: true), whole);
    expect(ranges, [null, 'bytes=4-']);
  });

  test('a server that sends the whole file again replaces the part', () async {
    expect(await load([4], knowsRanges: false), whole);
  });

  test('one that brings nothing more, try after try, fails with its own words', () async {
    await expectLater(load([4, ...List.filled(20, 0)]), throwsA(isA<HttpException>()));
    expect(ranges.length, 1 + resumeTries);
  });

  test('one that never brought anything fails at once', () async {
    await expectLater(load([0]), throwsA(isA<HttpException>()));
    expect(ranges, [null]);
  });
}
