import 'dart:math';

import 'package:app_store/site_app.dart';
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
  const ActionButton({required this.controller, required this.app, this.version, this.compact = false, super.key});

  final StoreController controller;
  final StoreApp app;

  /// A specific version (the detail page's list); null: what the status offers.
  final StoreVersion? version;

  /// The grid's small button; one that is off says why in a word.
  final bool compact;

  static final _small = ButtonStyle(
    padding: WidgetStateProperty.all(const EdgeInsets.symmetric(horizontal: AppSpacing.sm)),
    minimumSize: WidgetStateProperty.all(const Size(72, 26)),
    // A browser is touched: the small button keeps its look and takes a finger-sized target.
    tapTargetSize: siteApp ? MaterialTapTargetSize.padded : MaterialTapTargetSize.shrinkWrap,
    textStyle: WidgetStateProperty.all(const TextStyle(fontSize: 12)),
  );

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
      return OutlinedButton(
        style: compact ? _small : null,
        onPressed: () => controller.open(app),
        child: Text(controller.currentLabel(app)),
      );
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
      AppState.otherKey when compact => 'Other key',
      AppState.tooNew when compact => 'Old Android',
      _ when job?.error != null && compact => 'Retry',
      _ when have == null => controller.installLabel(app),
      _ when target != null && target.code <= have.code => controller.currentLabel(app),
      _ => 'Update',
    };
    return FilledButton(
      style: compact ? _small : null,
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

  /// What a tile needs at full size; a smaller cell scales it down.
  static const size = Size(96, siteApp ? 112 : 96);

  /// The room of the tile's button.
  static const double buttonHeight = siteApp ? 44 : 28;

  final StoreController controller;
  final StoreApp app;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) => InkWell(
    onTap: onOpen,
    borderRadius: BorderRadius.circular(AppRadius.md),
    child: FittedBox(
      fit: BoxFit.scaleDown,
      child: SizedBox.fromSize(
        size: size,
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            ShelfIcon(controller: controller, app: app, size: 44),
            Text(
              app.name,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              textScaler: TextScaler.noScaling,
              style: Theme.of(context).textTheme.labelMedium,
            ),
            const SizedBox(height: 2),
            SizedBox(
              height: buttonHeight,
              child: MediaQuery.withNoTextScaling(
                child: ActionButton(controller: controller, app: app, compact: true),
              ),
            ),
          ],
        ),
      ),
    ),
  );
}

/// Every app at once, with no scrolling: as many columns as give the largest tiles in the space there is.
class AppGrid extends StatelessWidget {
  const AppGrid({required this.controller, required this.apps, required this.onOpen, super.key});

  final StoreController controller;
  final List<StoreApp> apps;
  final void Function(StoreApp) onOpen;

  static int columnsFor(int count, Size space) {
    var best = 1;
    var bestScale = 0.0;
    for (var columns = 1; columns <= count; columns++) {
      final rows = (count / columns).ceil();
      final scale = min(space.width / columns / AppTile.size.width, space.height / rows / AppTile.size.height);
      // Past full size a tile grows no more: take the most columns that still show it whole.
      if (min(scale, 1) >= bestScale) {
        best = columns;
        bestScale = min(scale, 1);
      }
    }
    return best;
  }

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final columns = columnsFor(apps.length, box.biggest);
      final rows = (apps.length / columns).ceil();
      final width = box.maxWidth / columns;
      final height = min(box.maxHeight / rows, AppTile.size.height * 1.3);
      return Wrap(
        children: [
          for (final app in apps)
            SizedBox(
              // A hair under, so rounding never wraps the last one.
              width: width - 0.01,
              height: height,
              child: AppTile(controller: controller, app: app, onOpen: () => onOpen(app)),
            ),
        ],
      );
    },
  );
}
