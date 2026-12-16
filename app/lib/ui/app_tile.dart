import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/store/status.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

/// The app's icon from the shelf (Basic auth), or a placeholder.
class ShelfIcon extends StatelessWidget {
  const ShelfIcon({required this.controller, required this.app, this.size = 48, super.key});

  final StoreController controller;
  final StoreApp app;
  final double size;

  @override
  Widget build(BuildContext context) {
    final fallback = Icon(Icons.android, size: size * 0.7);
    final icon = app.icon;
    return ClipRRect(
      borderRadius: BorderRadius.circular(AppRadius.md),
      child: SizedBox.square(
        dimension: size,
        child: icon == null
            ? fallback
            : Image.network(
                controller.settings.resolve(icon).toString(),
                headers: controller.settings.headersFor(icon),
                errorBuilder: (_, _, _) => fallback,
              ),
      ),
    );
  }
}

/// The action for an app's status: Install, Update, Open, or a disabled button with its reason.
class ActionButton extends StatelessWidget {
  const ActionButton({required this.controller, required this.app, this.version, super.key});

  final StoreController controller;
  final StoreApp app;

  /// A specific version (the detail page's list); null: what the status offers.
  final StoreVersion? version;

  @override
  Widget build(BuildContext context) {
    final job = controller.jobs[app.package];
    if (job != null && job.error == null) {
      return SizedBox(
        width: 96,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            LinearProgressIndicator(value: job.progress),
            const SizedBox(height: AppSpacing.xs),
            Text(job.step, style: Theme.of(context).textTheme.labelSmall),
          ],
        ),
      );
    }
    final status = controller.statusFor(app);
    final target = version ?? status.target;
    if (version == null && status.state == AppState.current) {
      return OutlinedButton(onPressed: () => controller.bridge.launch(app.package), child: const Text('Open'));
    }
    final have = controller.installed[app.package];
    final blocked =
        target == null ||
        (have != null && target.code <= have.code) ||
        status.state == AppState.otherKey ||
        status.state == AppState.tooNew;
    final label = have == null ? 'Install' : 'Update';
    return FilledButton(
      onPressed: blocked
          ? null
          : () async {
              final failed = await controller.install(app, target);
              if (failed != null && context.mounted) showError(context, failed);
            },
      child: Text(label),
    );
  }
}

class AppTile extends StatelessWidget {
  const AppTile({required this.controller, required this.app, required this.onOpen, super.key});

  final StoreController controller;
  final StoreApp app;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) {
    final status = controller.statusFor(app);
    final error = controller.jobs[app.package]?.error;
    final latest = app.latest!;
    return ListTile(
      onTap: onOpen,
      leading: ShelfIcon(controller: controller, app: app),
      title: Text(app.name),
      subtitle: Text(
        error ?? '${latest.label} on the shelf · ${status.reason}',
        maxLines: 2,
        overflow: TextOverflow.ellipsis,
        style: error == null ? null : TextStyle(color: Theme.of(context).colorScheme.error),
      ),
      trailing: ActionButton(controller: controller, app: app),
    );
  }
}
