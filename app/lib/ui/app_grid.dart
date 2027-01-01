import 'dart:math';

import 'package:app_store/store/catalog.dart';
import 'package:app_store/store/controller.dart';
import 'package:app_store/ui/app_tile.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

/// The apps with no scrolling: all on one page when full-size tiles fit, else page by page (swipe or the arrows).
class AppGrid extends StatefulWidget {
  const AppGrid({required this.controller, required this.apps, required this.onOpen, super.key});

  final StoreController controller;
  final List<StoreApp> apps;
  final void Function(StoreApp) onOpen;

  /// The room of the row with the arrows.
  static const double pagerHeight = 48;

  /// How many full-size tiles fit beside and under each other.
  static (int columns, int rows) fit(Size space, [Size tile = AppTile.size]) =>
      (max(1, space.width ~/ tile.width), max(1, space.height ~/ tile.height));

  @override
  State<AppGrid> createState() => _AppGridState();
}

class _AppGridState extends State<AppGrid> {
  final _pages = PageController();
  int _page = 0;

  @override
  void dispose() {
    _pages.dispose();
    super.dispose();
  }

  void _turn(int page) => _pages.animateToPage(page, duration: kTabScrollDuration, curve: Curves.ease);

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, box) {
      final count = widget.apps.length;
      final tile = AppTile.sizeFor(context);
      final (columns, rows) = AppGrid.fit(box.biggest, tile);
      if (count <= columns * rows) {
        final used = max(1, min(count, columns));
        return _grid(widget.apps, used, box.biggest, (count / used).ceil(), tile);
      }
      final height = max(0, box.maxHeight - AppGrid.pagerHeight).toDouble();
      final (_, pageRows) = AppGrid.fit(Size(box.maxWidth, height), tile);
      final perPage = columns * pageRows;
      final pages = (count / perPage).ceil();
      // Fewer apps or a turned screen: the page shown may be past the end.
      final page = min(_page, pages - 1);
      return Column(
        children: [
          Expanded(
            child: PageView.builder(
              controller: _pages,
              itemCount: pages,
              onPageChanged: (page) => setState(() => _page = page),
              itemBuilder: (_, i) => _grid(
                widget.apps.sublist(i * perPage, min(count, (i + 1) * perPage)),
                columns,
                Size(box.maxWidth, height),
                pageRows,
                tile,
              ),
            ),
          ),
          SizedBox(
            height: AppGrid.pagerHeight,
            child: Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                IconButton(
                  tooltip: 'Previous',
                  icon: const Icon(Icons.chevron_left),
                  onPressed: page > 0 ? () => _turn(page - 1) : null,
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: AppSpacing.md),
                  child: Text('${page + 1} / $pages'),
                ),
                IconButton(
                  tooltip: 'Next',
                  icon: const Icon(Icons.chevron_right),
                  onPressed: page < pages - 1 ? () => _turn(page + 1) : null,
                ),
              ],
            ),
          ),
        ],
      );
    },
  );

  Widget _grid(List<StoreApp> apps, int columns, Size space, int rows, Size tile) {
    final cell = space.width / columns;
    final tall = min(space.height / rows, tile.height * 1.3);
    return Align(
      alignment: Alignment.topLeft,
      child: Wrap(
        children: [
          for (final app in apps)
            SizedBox(
              // A hair under, so rounding never wraps the last one.
              width: cell - 0.01,
              height: tall,
              child: AppTile(controller: widget.controller, app: app, onOpen: () => widget.onOpen(app)),
            ),
        ],
      ),
    );
  }
}
