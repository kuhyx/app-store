import 'package:app_store/store/client.dart';
import 'package:app_store/store/controller.dart';
import 'package:design_system/design_system.dart';
import 'package:material_ui/material_ui.dart';

/// The shelf URL and its read-only login (dufs user `appstore`, scoped to /apps).
class SettingsPage extends StatefulWidget {
  const SettingsPage({required this.controller, super.key});

  final StoreController controller;

  @override
  State<SettingsPage> createState() => _SettingsPageState();
}

class _SettingsPageState extends State<SettingsPage> {
  late final _url = TextEditingController(text: widget.controller.settings.url);
  late final _user = TextEditingController(text: widget.controller.settings.user);
  late final _pass = TextEditingController(text: widget.controller.settings.password);

  @override
  void dispose() {
    _url.dispose();
    _user.dispose();
    _pass.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    final s = ShelfSettings(url: _url.text.trim(), user: _user.text.trim(), password: _pass.text);
    await s.save();
    widget.controller.useSettings(s);
    if (mounted) Navigator.of(context).pop();
    await widget.controller.refresh();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('Settings')),
    body: ListView(
      padding: const EdgeInsets.all(AppSpacing.md),
      children: [
        TextField(
          controller: _url,
          decoration: const InputDecoration(labelText: 'Shelf'),
        ),
        const SizedBox(height: AppSpacing.md),
        TextField(
          controller: _user,
          decoration: const InputDecoration(labelText: 'User'),
        ),
        const SizedBox(height: AppSpacing.md),
        // Without a password the shelf shows only the apps of public repos.
        ListenableBuilder(
          listenable: _pass,
          builder: (context, _) => TextField(
            controller: _pass,
            obscureText: true,
            decoration: InputDecoration(
              labelText: 'Password',
              helperText: _pass.text.isEmpty ? 'Public' : 'Private',
              suffixIcon: Icon(_pass.text.isEmpty ? Icons.public : Icons.lock_open),
            ),
          ),
        ),
        const SizedBox(height: AppSpacing.lg),
        FilledButton(onPressed: _save, child: const Text('Save')),
      ],
    ),
  );
}
