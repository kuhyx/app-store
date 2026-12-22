import 'package:web/web.dart' as web;

/// Opens `url` in a new tab; a release file starts downloading and the tab closes itself.
void openLink(Uri url) {
  (web.HTMLAnchorElement()
        ..href = url.toString()
        ..target = '_blank'
        ..rel = 'noopener noreferrer')
      .click();
}
