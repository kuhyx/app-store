import 'package:app_store/site/site_controller.dart';
import 'package:app_store/store/catalog.dart' as shelf;
import 'package:app_store/ui/home_page.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

/// The browser build: the store's own pages, with "add your own" where Settings is.
class SiteStore extends StatelessWidget {
  const SiteStore({required this.controller, super.key});

  final SiteStoreController controller;

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'App Store',
    theme: buildLightTheme(),
    darkTheme: buildDarkTheme(),
    home: HomePage(
      controller: controller,
      toolbar: Builder(
        builder: (context) => IconButton(
          tooltip: 'Add your own',
          icon: const Icon(Icons.add),
          onPressed: () =>
              Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => AddOwnPage(controller: controller))),
        ),
      ),
      pageActions: _pageActions,
    ),
  );

  List<Widget> _pageActions(BuildContext context, shelf.StoreApp app) => [
    if (isOwn(app))
      IconButton(
        tooltip: 'Remove',
        icon: const Icon(Icons.delete_outline),
        onPressed: () async {
          Navigator.of(context).pop();
          await controller.removeOwn(app);
        },
      ),
  ];
}

/// A name, a link and maybe a version, kept in this browser.
class AddOwnPage extends StatefulWidget {
  const AddOwnPage({required this.controller, super.key});

  final SiteStoreController controller;

  @override
  State<AddOwnPage> createState() => _AddOwnPageState();
}

class _AddOwnPageState extends State<AddOwnPage> {
  final _name = TextEditingController();
  final _link = TextEditingController();
  final _version = TextEditingController();
  String? _problem;

  @override
  void dispose() {
    _name.dispose();
    _link.dispose();
    _version.dispose();
    super.dispose();
  }

  Future<void> _add() async {
    final problem = await widget.controller.addOwn(_name.text, _link.text, _version.text);
    if (!mounted) return;
    if (problem == null) return Navigator.of(context).pop();
    setState(() => _problem = problem);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Add your own')),
    body: ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        TextField(
          controller: _name,
          decoration: const InputDecoration(labelText: 'Name'),
        ),
        const SizedBox(height: AppSpacing.md),
        TextField(
          controller: _link,
          keyboardType: TextInputType.url,
          decoration: const InputDecoration(labelText: 'Link', helperText: 'Kept in this browser only.'),
        ),
        const SizedBox(height: AppSpacing.md),
        TextField(
          controller: _version,
          decoration: const InputDecoration(labelText: 'Version (optional)'),
        ),
        if (_problem case final problem?) ...[
          const SizedBox(height: AppSpacing.md),
          Text(problem, style: TextStyle(color: Theme.of(context).colorScheme.error)),
        ],
        const SizedBox(height: AppSpacing.lg),
        FilledButton(onPressed: _add, child: const Text('Add')),
      ],
    ),
  );
}
