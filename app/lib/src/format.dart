import 'strings.dart';

/// Bangla digits (০-৯) typed by the client become 0-9, so "১২" is read as 12.
String latinDigits(String text) {
  const bangla = '০১২৩৪৫৬৭৮৯';
  final out = StringBuffer();
  for (final c in text.split('')) {
    final i = bangla.indexOf(c);
    out.write(i < 0 ? c : '$i');
  }
  return out.toString();
}

String _group(int n) {
  final s = n.abs().toString();
  final out = StringBuffer(n < 0 ? '-' : '');
  for (var i = 0; i < s.length; i++) {
    if (i > 0 && (s.length - i) % 3 == 0) out.write(',');
    out.write(s[i]);
  }
  return out.toString();
}

/// A whole amount with its currency, for example ৳9,940. Rounded to whole money: it is only a guide.
String money(String currency, num value) => (currency == 'BDT' ? '৳' : '$currency ') + _group(value.round());

/// A quantity: whole shares as they are, coins with up to 6 decimals, never as 1e-6 and without trailing zeros.
String qtyText(num value) {
  if (value == value.roundToDouble()) return value.round().toString();
  return value.toStringAsFixed(6).replaceFirst(RegExp(r'\.?0+$'), '');
}

/// A coin price: up to 8 decimals (a cheap coin costs far less than 0.01), at least two.
String coinPrice(num value) => value.toStringAsFixed(8).replaceFirst(RegExp(r'(?<=\.\d\d\d*?)0+$'), '');

/// A price of one share or one coin, with its currency.
String unitPrice(String currency, num value, {required bool coin}) =>
    coin ? '$currency ${coinPrice(value)}' : moneyExact(currency, value);

/// A price with two decimals, as the broker shows it.
String price(num value) => value.toStringAsFixed(2);

/// "28 ডিসেম্বর 15:02" in Dhaka time (UTC+6), whatever the phone's own time zone is.
String dhakaTime(String iso) {
  final t = DateTime.parse(iso).toUtc().add(const Duration(hours: 6));
  final h = t.hour.toString().padLeft(2, '0');
  final m = t.minute.toString().padLeft(2, '0');
  return '${Words.dayMonth(t)} $h:$m';
}

/// An exact amount with its currency, with thousands marks, for example ৳540.15 or ৳5,000.00.
String moneyExact(String currency, num value) {
  final exact = price(value.abs());
  final dot = exact.indexOf('.');
  final whole = _group(int.parse(exact.substring(0, dot)));
  return (currency == 'BDT' ? '৳' : '$currency ') + (value < 0 ? '-' : '') + whole + exact.substring(dot);
}
