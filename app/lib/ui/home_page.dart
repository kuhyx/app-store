import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/app_page.dart';
import 'package:app_store/ui/app_tile.dart';
import 'package:app_store/ui/settings_page.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

class HomePage extends StatefulWidget {
  const HomePage({required this.controller, this.toolbar, this.pageActions, super.key});

  final StoreController controller;

  /// The app bar's button in place of Settings (the browser build's "add your own").
  final Widget? toolbar;

  /// Extra buttons on one app's page.
  final List<Widget> Function(BuildContext, StoreApp)? pageActions;

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> with WidgetsBindingObserver {
  StoreController get c => widget.controller;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  // Back from Android's installer or settings: the installed versions may have changed.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && c.catalog != null) c.refreshInstalled();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: c,
    builder: (context, _) {
      final updates = c.updatable.length;
      return Scaffold(
        appBar: AppBar(
          title: const Text('App Store'),
          actions: [
            if (updates > 0 && c.canUpdateAll)
              TextButton.icon(
                onPressed: !c.busy ? () => c.updateAll() : null,
                icon: const Icon(Icons.system_update),
                label: Text('Update $updates'),
              ),
            widget.toolbar ??
                IconButton(
                  tooltip: 'Settings',
                  icon: const Icon(Icons.settings),
                  onPressed: () =>
                      Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => SettingsPage(controller: c))),
                ),
          ],
          bottom: c.loading
              ? const PreferredSize(preferredSize: Size.fromHeight(2), child: LinearProgressIndicator(minHeight: 2))
              : null,
        ),
        body: RefreshIndicator(onRefresh: c.refresh, child: _body(context)),
      );
    },
  );

  Widget _body(BuildContext context) {
    final apps = c.apps;
    if (apps.isEmpty) {
      final title = c.error != null ? 'Shelf not reachable' : (c.loading ? 'Loading the shelf' : 'The shelf is empty');
      final message =
          c.error ?? c.catalog?.notice ?? (c.loading ? c.settings.url : 'Sessions add apps with store.sh release');
      return ListView(
        children: [
          const SizedBox(height: AppSpacing.xxl),
          EmptyState(
            icon: c.error != null ? Icons.cloud_off : Icons.inventory_2_outlined,
            title: title,
            message: message,
          ),
        ],
      );
    }
    final notice = c.catalog?.notice;
    // One screen high: nothing to scroll, but a pull still refreshes.
    return LayoutBuilder(
      builder: (context, box) => SingleChildScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        child: SizedBox(
          height: box.maxHeight,
          child: SafeArea(
            top: false,
            child: Column(
              children: [
                if (notice != null) _banner(notice, AppPillTone.warning, Icons.info_outline),
                if (c.error case final error?) _banner(error, AppPillTone.danger, Icons.error_outline),
                Expanded(
                  child: AppGrid(
                    controller: c,
                    apps: apps,
                    onOpen: (app) => Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (_) => AppPage(controller: c, app: app, actions: widget.pageActions),
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _banner(String line, AppPillTone tone, IconData icon) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.xs),
    child: AppBanner(line, tone: tone, icon: icon),
  );
}
