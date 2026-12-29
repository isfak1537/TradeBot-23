/// Every word the client reads that is written in the app. No price, amount or advice is written here:
/// those come from the server. Bangla for the client, English only for fixed trading words the design keeps
/// (order, Save, Low balance, broker app).
class Words {
  Words._();

  // Login
  static const loginTitle = 'লগইন';
  static const username = 'ব্যবহারকারীর নাম';
  static const password = 'পাসওয়ার্ড';
  static const loginButton = 'ঢুকুন';
  static const wrongLogin = 'নাম বা পাসওয়ার্ড ঠিক নয়।';
  static const tooManyAttempts = 'অনেকবার ভুল হয়েছে। কিছুক্ষণ পরে আবার চেষ্টা করুন।';
  static const fillBoth = 'নাম আর পাসওয়ার্ড দুটোই লিখুন।';
  static const loggedOutNotTold = 'বের হয়েছেন, কিন্তু সার্ভারকে জানানো যায়নি। এই ফোনে আর লগইন নেই।';
  static const sessionExpired = 'লগইনের সময় শেষ। আবার ঢুকুন।';

  // Problems
  static const noConnection = 'ইন্টারনেট নেই বা সার্ভারে পৌঁছানো যাচ্ছে না। পুরনো হিসাব দেখানো হচ্ছে না।';
  static const retry = 'আবার চেষ্টা করুন';
  static const notAllowed = 'সার্ভার এখন এটা নিচ্ছে না। হয়তো order-এর অবস্থা বদলে গেছে। ফিরে গিয়ে আবার দেখুন।';
  static const serverProblem = 'সার্ভারে সমস্যা হয়েছে। একটু পরে আবার চেষ্টা করুন।';
  static const orderNotFound = 'এই order আর পাওয়া যাচ্ছে না।';
  static const badServerAddress = 'সার্ভারের ঠিকানা ঠিক নেই। অ্যাপ বানানোর সময় https ঠিকানা দিতে হবে।';

  // Main
  static const refresh = 'নতুন করে দেখুন';
  static const logout = 'বের হন';
  static const noOrders = 'এখন দেওয়ার মতো কোনো order নেই।';
  static String mainTitle(int n) => 'পরের লেনদেনে $nটা order দিন';
  static const buy = 'কিনুন';
  static const sell = 'বেচুন';
  static const sharesUnit = 'টা শেয়ার';
  static const aboutAmount = 'প্রায়';
  static const lowBalance = 'Low balance';
  static const lowBalanceHelp = 'টাকা কম। চাইলে টাকা যোগ করে কিনতে পারেন, তখন order খুলে জানান।';
  static const oneShareCost = 'এক শেয়ারের খরচ';
  static const available = 'হাতে আছে';
  static const blockedTitle = 'খবরের কারণে আটকানো, দেওয়া যাবে না';
  static const totalValue = 'মোট মূল্য';
  static const lastRun = 'Bot শেষ চলেছে';
  static const lastRunFailed = 'Bot ঠিকমতো চলেনি';
  static const paperBanner = 'নকল টাকা';
  static const paperHelp = 'এটা নকল টাকার হিসাব। আসল টাকা নয়।';

  static String modeLabel(String mode) => switch (mode) {
        'paper' => paperBanner,
        'alert' => 'আপনি order দেন',
        'live' => 'Bot নিজে order দেয়',
        _ => 'বন্ধ',
      };

  static String marketName(String market) => switch (market) {
        'dse' => 'DSE',
        'cse' => 'CSE',
        'binance' => 'Crypto',
        'us' => 'US শেয়ার',
        _ => market,
      };

  // Order
  static const orderTitle = 'Broker app-এ এই order দিন';
  static const when = 'কখন';
  static const lastClose = 'আজকের দাম';
  static const costAbout = 'খরচ প্রায়';
  static const getAbout = 'পাবেন প্রায়';
  static const why = 'কেন বলছে';
  static const newsNote = 'খবর';
  static const blockedNote = 'খবরের কারণে এই order আটকানো। এটা শুধু জানার জন্য, দেওয়া যাবে না।';
  static const botSendsNote = 'এই order bot নিজে পাঠায়, আপনার কিছু করার নেই।';
  static const alreadyAnswered = 'এই order-এর উত্তর দেওয়া হয়ে গেছে।';
  static const confirmOrder = 'Order দিয়েছি';
  static const skipOrder = 'দিইনি';
  static const back = 'পিছনে';

  // Confirm
  static const confirmTitle = 'কত দামে, কতটা পেলেন?';
  static const confirmHelp = 'Broker app-এর order history দেখে বসান।';
  static String priceLabel(String currency) => currency == 'BDT' ? 'প্রতি শেয়ারের দাম, টাকায়' : 'প্রতি শেয়ারের দাম, $currency';
  static const newsNotChecked = 'খবর দেখা হয়নি। কেনার আগে নিজে খবর দেখে নিন।';
  static const qtyLabel = 'কতটা শেয়ার';
  static const totalCost = 'মোট খরচ, fee সহ';
  static const totalGet = 'মোট, fee ছাড়া';
  static const exactlyAsPlanned = 'ঠিক যত ধরা ছিল।';
  static const qtyMinus = 'একটা কমান';
  static const qtyPlus = 'একটা বাড়ান';
  static const priceMinus = 'দাম 10 পয়সা কমান';
  static const pricePlus = 'দাম 10 পয়সা বাড়ান';
  static const save = 'Save করুন';
  static const badQty = 'শেয়ারের সংখ্যা ১ বা তার বেশি পূর্ণ সংখ্যা হতে হবে।';
  static const badPrice = 'দাম শূন্যের বেশি একটা সংখ্যা হতে হবে।';

  static String fewerShares(num n, {bool sell = false}) => 'বাকি $nটা ${sell ? 'বেচা' : 'কেনা'} হয়নি ধরা হবে।';
  static String asPlanned(String expected, String diff, bool more) => 'ধরা ছিল $expected, তার চেয়ে $diff ${more ? 'বেশি' : 'কম'}।';

  // Skip
  static const skipTitle = 'কেন দেননি?';
  static const skipHelp = 'Bot এই শেয়ারটা হিসাব থেকে বাদ দেবে, তাই ফলাফল সত্যি থাকবে।';
  static const skipReasons = [
    'সময় পাইনি',
    'দাম অনেক বেড়ে গিয়েছিল',
    'টাকা কম ছিল',
    'এই শেয়ার কিনতে চাইনি',
  ];

  // Done
  static const saved = 'সেভ হয়েছে';
  static const doneAll = 'আজকের কাজ শেষ';
  static const doneMore = 'সেভ হয়েছে, আরও order আছে';
  static const doneNext = 'পরের order';
  static const doneBack = 'আজ-এর পাতায় ফিরুন';
  static const cash = 'হাতে নগদ';
  static const holdings = 'হাতে শেয়ার';
  static const companies = 'টা কোম্পানি';
  static String savedLine(num qty, String price) => '$qtyটা, প্রতিটা $price';

  // Dates
  static const _days = ['সোমবার', 'মঙ্গলবার', 'বুধবার', 'বৃহস্পতিবার', 'শুক্রবার', 'শনিবার', 'রবিবার'];
  static const _months = [
    'জানুয়ারি', 'ফেব্রুয়ারি', 'মার্চ', 'এপ্রিল', 'মে', 'জুন', 'জুলাই', 'আগস্ট', 'সেপ্টেম্বর', 'অক্টোবর', 'নভেম্বর', 'ডিসেম্বর',
  ];

  static String dateLine(DateTime d) => '${_days[d.weekday - 1]}, ${d.day} ${_months[d.month - 1]}';
  static String dayMonth(DateTime d) => '${d.day} ${_months[d.month - 1]}';
}
