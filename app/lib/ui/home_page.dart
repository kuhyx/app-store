import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/app_page.dart';
import 'package:app_store/ui/app_tile.dart';
import 'package:app_store/ui/settings_page.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

const selfPackage = 'com.kuhy.app_store';

class HomePage extends StatefulWidget {
  const HomePage({required this.controller, super.key});

  final StoreController controller;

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
            if (updates > 0)
              TextButton.icon(
                onPressed: c.jobs.isEmpty ? () => c.updateAll(selfPackage) : null,
                icon: const Icon(Icons.system_update),
                label: Text('Update $updates'),
              ),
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
    final apps = c.catalog?.apps ?? const [];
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
    return ListView(
      children: [
        if (notice != null)
          Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Text(notice, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
        if (c.error != null)
          Padding(
            padding: const EdgeInsets.all(AppSpacing.md),
            child: Text(c.error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
          ),
        for (final app in apps)
          AppTile(
            controller: c,
            app: app,
            onOpen: () => Navigator.of(context).push(
              MaterialPageRoute<void>(
                builder: (_) => AppPage(controller: c, app: app),
              ),
            ),
          ),
      ],
    );
  }
}
