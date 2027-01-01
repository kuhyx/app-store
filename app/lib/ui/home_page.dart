import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/app_grid.dart';
import 'package:app_store/ui/detail_page.dart';
import 'package:app_store/ui/settings_page.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

class HomePage extends StatefulWidget {
  const HomePage({required this.controller, this.toolbar, this.pageActions, super.key});

  final StoreController controller;

  /// The button in place of Settings (the browser build's "add your own").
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
      return AppPage(
        name: 'App Store',
        body: SafeArea(
          top: false,
          child: Column(
            children: [
              if (c.loading) const LinearProgressIndicator(),
              Expanded(
                child: RefreshIndicator(onRefresh: c.refresh, child: _body(context)),
              ),
              // The grid fills the screen, so the buttons stand under it and cover no tile.
              Row(
                mainAxisAlignment: MainAxisAlignment.end,
                children: [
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
                            Navigator.of(context)
                                .push(MaterialPageRoute<void>(builder: (_) => SettingsPage(controller: c))),
                      ),
                ],
              ),
            ],
          ),
        ),
      );
    },
  );

  Widget _body(BuildContext context) {
    final apps = c.apps;
    if (apps.isEmpty) {
      final title = c.error != null ? 'Error' : (c.loading ? 'Loading' : 'Empty');
      final message = c.error ?? c.catalog?.notice ?? (c.loading ? c.settings.url : 'store.sh');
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
          child: Column(
            children: [
              if (notice != null) _noticeCard(context, notice, AppPillTone.warning, Icons.info_outline),
              if (c.error case final error?) _noticeCard(context, error, AppPillTone.danger, Icons.error_outline),
              Expanded(
                child: AppGrid(
                  controller: c,
                  apps: apps,
                  onOpen: (app) => Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => DetailPage(controller: c, app: app, actions: widget.pageActions),
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _noticeCard(BuildContext context, String line, AppPillTone tone, IconData icon) => Padding(
    padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: AppSpacing.xs),
    child: AppCard(
      padding: EdgeInsets.zero,
      child: ListTile(
        leading: Icon(icon, color: tone.iconColor(Theme.of(context).colorScheme)),
        title: Text(line),
      ),
    ),
  );
}
