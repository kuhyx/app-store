import 'package:app_store/site/open_link.dart';
import 'package:app_store/site/site_controller.dart';
import 'package:app_store/site/site_pages.dart';
import 'package:app_store/site_app.dart';
import 'package:app_store/store/auto_update.dart';
import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/home_page.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  if (siteApp) {
    final site = SiteStoreController(openLink: openLink);
    runApp(SiteStore(controller: site));
    return site.refresh();
  }
  final controller = StoreController(settings: await ShelfSettings.load());
  runApp(StoreApp(controller: controller));
  await openStore(controller);
}

/// Runs with no window, started by `AutoUpdateJob.kt` about every 15 minutes and at each change of the shelf.
@pragma('vm:entry-point')
Future<void> autoUpdateMain() async {
  WidgetsFlutterBinding.ensureInitialized();
  const bridge = PackageBridge();
  var again = false;
  try {
    await clearBackgroundDir();
    final controller = StoreController(settings: await ShelfSettings.load(), cacheDir: backgroundDir, background: true);
    await backgroundUpdate(controller);
    again = controller.waiting;
  } finally {
    await bridge.autoDone(again: again);
  }
}

class StoreApp extends StatelessWidget {
  const StoreApp({required this.controller, super.key});

  final StoreController controller;

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'App Store',
    theme: buildLightTheme(),
    darkTheme: buildDarkTheme(),
    home: HomePage(controller: controller),
  );
}
