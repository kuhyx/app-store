import 'package:app_store/site/site_controller.dart';
import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/store/status.dart';
import 'package:app_store/ui/app_tile.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

/// One app: its status, and every version the shelf keeps with what changed.
class DetailPage extends StatelessWidget {
  const DetailPage({required this.controller, required this.app, this.actions, super.key});

  final StoreController controller;
  final StoreApp app;
  final List<Widget> Function(BuildContext, StoreApp)? actions;

  @override
  Widget build(BuildContext context) => ListenableBuilder(
    listenable: controller,
    builder: (context, _) {
      final status = controller.statusFor(app);
      final error = controller.jobs[app.package]?.error;
      final text = Theme.of(context).textTheme;
      return AppPage(
        name: app.name,
        actions: actions?.call(context, app) ?? const [],
        body: ListView(
          padding: const EdgeInsets.all(AppSpacing.md).add(AppPage.room),
          children: [
            Row(
              children: [
                ShelfIcon(controller: controller, app: app, size: 64),
                const SizedBox(width: AppSpacing.md),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(app.name, style: text.titleLarge),
                      // A visitor's own link has no package, only an internal id.
                      if (!app.package.startsWith(ownPrefix)) Text(app.package, style: text.bodySmall),
                      if (app.repo != null) Text(app.repo!, style: text.bodySmall),
                    ],
                  ),
                ),
                ActionButton(controller: controller, app: app),
              ],
            ),
            const SizedBox(height: AppSpacing.sm),
            if (status.reason.isNotEmpty)
              Row(
                children: [
                  Icon(_stateIcon(status.state), size: 18),
                  const SizedBox(width: AppSpacing.xs),
                  Expanded(child: Text(status.reason)),
                ],
              ),
            if (error != null)
              AppCard(
                padding: EdgeInsets.zero,
                child: ListTile(
                  leading: Icon(
                    Icons.error_outline,
                    color: AppPillTone.danger.iconColor(Theme.of(context).colorScheme),
                  ),
                  title: Text(error),
                ),
              ),
            const SectionHeader('Versions'),
            for (final v in app.versions) _VersionCard(controller: controller, app: app, version: v),
          ],
        ),
      );
    },
  );
}

IconData _stateIcon(AppState state) => switch (state) {
  AppState.notInstalled => Icons.link,
  AppState.update => Icons.history,
  AppState.current => Icons.check_circle_outline,
  AppState.newerInstalled => Icons.fast_forward,
  AppState.hidden => Icons.visibility_off,
  AppState.otherKey => Icons.key_off,
  AppState.tooNew => Icons.android,
};

class _VersionCard extends StatelessWidget {
  const _VersionCard({required this.controller, required this.app, required this.version});

  final StoreController controller;
  final StoreApp app;
  final StoreVersion version;

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final added = version.added?.toLocal();
    final when = added == null
        ? ''
        : '${added.year}-${_two(added.month)}-${_two(added.day)} ${_two(added.hour)}:${_two(added.minute)}';
    final meta = [
      when,
      if (version.size > 0) '${(version.size / (1 << 20)).toStringAsFixed(1)} MB',
      ?version.commit,
    ].where((s) => s.isNotEmpty).join(' · ');
    return AppCard(
      margin: const EdgeInsets.symmetric(vertical: AppSpacing.xs),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text(version.label, style: text.titleMedium)),
              ActionButton(controller: controller, app: app, version: version),
            ],
          ),
          Text(meta, style: text.bodySmall),
          if (version.notes.isNotEmpty) ...[
            const SizedBox(height: AppSpacing.sm),
            for (final line in version.notes.split('\n')) Text('• $line', style: text.bodyMedium),
          ],
        ],
      ),
    );
  }
}

String _two(int n) => n.toString().padLeft(2, '0');
