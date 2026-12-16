import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/home_page.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final controller = StoreController(settings: await ShelfSettings.load());
  runApp(StoreApp(controller: controller));
  await controller.refresh();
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
