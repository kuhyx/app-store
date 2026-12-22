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

/// Runs with no window, started by `AutoUpdateJob.kt` about every hour on Wi-Fi.
@pragma('vm:entry-point')
Future<void> autoUpdateMain() async {
  WidgetsFlutterBinding.ensureInitialized();
  const bridge = PackageBridge();
  try {
    await clearBackgroundDir();
    await backgroundUpdate(StoreController(settings: await ShelfSettings.load(), cacheDir: backgroundDir));
  } finally {
    await bridge.autoDone();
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
