import 'package:url_launcher/url_launcher.dart';

/// Opens an address in the phone's browser. Tests replace it, so no test opens a real page.
typedef LinkOpener = Future<bool> Function(Uri uri);

Future<bool> openInBrowser(Uri uri) => launchUrl(uri, mode: LaunchMode.externalApplication);

/// A news or suggestion link is opened only when it is a plain https address. The text comes from the server and
/// from news sites, so it is never trusted: no javascript:, no http:, no address with a name and password inside.
Uri? safeLink(String? text) {
  if (text == null || text.length > 2000) return null;
  final uri = Uri.tryParse(text.trim());
  if (uri == null || uri.scheme != 'https' || uri.host.isEmpty || uri.userInfo.isNotEmpty) return null;
  return uri;
}
