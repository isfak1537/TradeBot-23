import 'package:material_ui/material_ui.dart';

import 'screens/main_screen.dart';
import 'screens/result_screen.dart';
import 'screens/safety_screen.dart';
import 'screens/shares_screen.dart';
import 'strings.dart';

/// The four tabs of the design: Today, Shares, Result, Safety. A tab loads fresh data every time it opens.
class HomeShell extends StatefulWidget {
  const HomeShell({super.key, required this.onLogout});

  final VoidCallback onLogout;

  @override
  State<HomeShell> createState() => _HomeShellState();
}

class _HomeShellState extends State<HomeShell> {
  int _tab = 0;

  @override
  Widget build(BuildContext context) => Scaffold(
        body: switch (_tab) {
          0 => MainScreen(key: const ValueKey('tab-page-0'), onLogout: widget.onLogout),
          1 => const SharesScreen(key: ValueKey('tab-page-1')),
          2 => const ResultScreen(key: ValueKey('tab-page-2')),
          _ => const SafetyScreen(key: ValueKey('tab-page-3')),
        },
        bottomNavigationBar: NavigationBar(
          selectedIndex: _tab,
          onDestinationSelected: (i) => setState(() => _tab = i),
          destinations: const [
            NavigationDestination(key: Key('tab-today'), icon: Icon(Icons.today_outlined), selectedIcon: Icon(Icons.today), label: Words.tabToday),
            NavigationDestination(key: Key('tab-shares'), icon: Icon(Icons.pie_chart_outline), selectedIcon: Icon(Icons.pie_chart), label: Words.tabShares),
            NavigationDestination(key: Key('tab-result'), icon: Icon(Icons.show_chart), selectedIcon: Icon(Icons.show_chart), label: Words.tabResult),
            NavigationDestination(key: Key('tab-safety'), icon: Icon(Icons.shield_outlined), selectedIcon: Icon(Icons.shield), label: Words.tabSafety),
          ],
        ),
      );
}
