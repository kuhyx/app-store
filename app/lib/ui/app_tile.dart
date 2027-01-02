import 'dart:math';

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
    return AppPhoto(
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
  const ActionButton({required this.controller, required this.app, this.version, this.compact = false, super.key});

  final StoreController controller;
  final StoreApp app;

  /// A specific version (the detail page's list); null: what the status offers.
  final StoreVersion? version;

  /// The grid's button; one that is off says why in a word.
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final job = controller.jobs[app.package];
    final running = job != null && job.error == null;
    // One install, one bar: a row of the version list only goes grey meanwhile.
    if (running && version == null) {
      return SizedBox(
        width: compact ? 80 : 96,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            LinearProgressIndicator(value: job.progress),
            SizedBox(height: compact ? 2 : AppSpacing.xs),
            Text(job.step, maxLines: 1, style: Theme.of(context).textTheme.labelSmall),
          ],
        ),
      );
    }
    final status = controller.statusFor(app);
    final target = version ?? status.target;
    if (version == null && (status.state == AppState.current || status.state == AppState.newerInstalled)) {
      return OutlinedButton(onPressed: () => controller.open(app), child: Text(controller.currentLabel(app)));
    }
    final have = controller.installed[app.package];
    final blocked =
        running ||
        target == null ||
        (!controller.anyVersion && have != null && target.code <= have.code) ||
        status.state == AppState.hidden ||
        status.state == AppState.otherKey ||
        status.state == AppState.tooNew;
    final label = switch (status.state) {
      AppState.hidden => 'Hidden',
      AppState.otherKey when compact => 'Key',
      AppState.tooNew when compact => 'Android',
      _ when job?.error != null && compact => 'Retry',
      _ when have == null => controller.installLabel(app),
      _ when target != null && target.code <= have.code => controller.currentLabel(app),
      _ => 'Update',
    };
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

/// One app in the home grid: icon, name and its action. The tap opens its page, which says the rest.
class AppTile extends StatelessWidget {
  const AppTile({required this.controller, required this.app, required this.onOpen, super.key});

  /// The least room of a tile: what does not fit goes on the next page, nothing is scaled down.
  static const size = Size(100, 128);

  /// [size] at the phone's text size: a tile grows with its words, so fewer fit a page.
  static Size sizeFor(BuildContext context) {
    final grown = max(1.0, MediaQuery.textScalerOf(context).scale(14) / 14);
    return Size(size.width * grown, size.height + (grown - 1) * 60);
  }

  final StoreController controller;
  final StoreApp app;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) => AppCard(
    onTap: onOpen,
    padding: EdgeInsets.zero,
    margin: const EdgeInsets.all(2),
    child: Column(
      mainAxisAlignment: MainAxisAlignment.center,
      children: [
        ShelfIcon(controller: controller, app: app, size: 44),
        Text(app.name, maxLines: 1, overflow: TextOverflow.ellipsis, style: Theme.of(context).textTheme.labelMedium),
        const SizedBox(height: 2),
        // A least height on the button itself would draw it 48 px high, not 32.
        ConstrainedBox(
          constraints: const BoxConstraints(minHeight: AppButtonSize.touch),
          child: Center(
            widthFactor: 1,
            heightFactor: 1,
            child: ActionButton(controller: controller, app: app, compact: true),
          ),
        ),
      ],
    ),
  );
}
