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
  static const loggedOutStillOn = 'এই phone-এ notification এখনো আসতে পারে। আবার login করে একবার Logout চাপুন।';
  static const loggedOutOffline = 'Internet নেই, তাই এই phone-এ notification আরও কিছুক্ষণ আসতে পারে। Internet চালু করে app একবার খুলুন।';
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
  static const coinsUnit = 'কয়েন';
  static const coinQtyLabel = 'কতটা কয়েন';
  static const smallestOrder = 'সবচেয়ে ছোট অর্ডারের খরচ';
  static const withoutFee = 'ফি ধরা হয়নি।';
  static const badCoinQty = 'সংখ্যাটা ঠিক করে লিখুন (দশমিকের পরে ৬টা পর্যন্ত)';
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
  static const notBought = 'আসলে কিনিনি';
  static const notSold = 'আসলে বেচিনি';
  static const undoFillAsk = 'আপনার আগের উত্তর bot-এর হিসাব থেকে তুলে নেওয়া হবে। ঠিক আছে?';
  static const answeredTitle = 'উত্তর দেওয়া অর্ডার, ভুল হলে ফেরানো যায়';
  static const undoFillYes = 'হ্যাঁ, তুলে নিন';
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
  static String savedLine(String qty, String price) => '$qty, প্রতিটা $price';

  // Tabs and Stop button
  static const tabToday = 'আজ';
  static const tabShares = 'শেয়ার';
  static const tabResult = 'ফলাফল';
  static const tabSafety = 'নিরাপত্তা';
  static const stopButton = 'থামান';
  static const wrongPassword = 'পাসওয়ার্ড ঠিক নয়।';
  static const noItems = 'এখানে এখন কিছু নেই।';

  // Stop and Resume
  static const askStopTitle = 'সব থামাবেন?';
  static const noNewOrders = 'নতুন order আসবে না';
  static const waitingOrdersCancelled = 'অপেক্ষায় থাকা order বাতিল হবে।';
  static const sharesStayYours = 'হাতের শেয়ার আপনারই থাকবে';
  static const botSellsNothing = 'Bot আর বেচতে বলবে না, দেখভাল আপনার।';
  static const doStop = 'হ্যাঁ, থামান';
  static const stoppedTitle = 'সব থেমে গেছে';
  static const ordersCancelled = 'অপেক্ষায় থাকা order-ও বাতিল।';
  static const needPasswordToResume = 'আবার চালু করতে password লাগবে';
  static const phoneInOtherHands = 'ফোন অন্য কারও হাতে গেলেও তিনি চালু করতে পারবেন না।';
  static const undoHelp = 'ভুলে চাপলে 30 সেকেন্ড পর্যন্ত ফেরানো যায়।';
  static const undoStop = 'থামানো বাতিল করুন';
  static const undoTooLate = 'ফেরানোর সময় শেষ। password দিয়ে চালু করুন।';
  static const resumeButton = 'আবার চালু করুন';
  static const haltedTitle = 'ক্ষতির সীমায় পৌঁছে bot নিজে থেমেছে';
  static const nowValue = 'এখনকার মূল্য';
  static const stopsBelow = 'এর নিচে নামলে সব থামে';
  static String lossLimitRestarts(String pct) => 'চালু করলে $pct% ক্ষতির সীমা আজকের মূল্য থেকে নতুন করে গোনা হবে।';
  static const allRunning = 'সব চালু আছে';
  static const stoppedIn = 'থেমে আছে';
  static String stoppedNotice(String markets) => 'থামানো আছে: $markets';
  static String haltedNotice(String markets) => 'ক্ষতির সীমায় থেমে আছে: $markets';
  static const silentSellsNothing = 'Bot কেনা বা বেচার কথা বলবে না। হাতের শেয়ার বিক্রি হয়নি।';
  static const haltedSellYours = 'নতুন কেনা বন্ধ। হাতের শেয়ার থাকলে বেচার order দেখুন।';

  // Shares
  static const sharesTitle = 'হাতের শেয়ার';
  static const inShares = 'মোট মূল্য';
  static const cashLabel = 'নগদ';
  static const noShares = 'হাতে কোনো শেয়ার নেই।';
  static String boughtAt(String qty, String price) => '$qty, কেনা $price';
  static const sellFromTomorrow = 'বেচা যাবে কাল থেকে';
  static const profitLabel = 'লাভ বা লোকসান';
  static const beforeFees = 'fee কাটার আগে।';
  static const priceNow = 'এখনকার দাম';
  static const lastClosePrice = 'শেষ বন্ধের দাম';
  static const boughtPrice = 'কেনা দাম';
  static const boughtOn = 'কেনা হয়েছে';
  static const youHold = 'হাতে আছে';
  static const countUnit = 'টা';
  static const shareNews = 'এই শেয়ারের খবর';

  // News
  static const newsTitle = 'খবর';
  static const openNews = 'সব খবর দেখুন';
  static const marketNews = 'পুরো বাজারের খবর';
  static const sharesNews = 'শেয়ারের খবর';
  static const readSource = 'মূল খবর পড়ুন';
  static const linkFailed = 'লিংকটা খোলা গেল না।';
  static String direction(String d) => switch (d) {
        'good' => 'ভালো খবর',
        'bad' => 'খারাপ খবর',
        _ => 'নিরপেক্ষ',
      };
  static String event(String e) => switch (e) {
        'trading_halt' => 'লেনদেন বন্ধ',
        'z_category' => 'Z category',
        'regulator_action' => 'নিয়ন্ত্রকের পদক্ষেপ',
        'audit_problem' => 'অডিটে সমস্যা',
        'default_or_fraud' => 'ঋণখেলাপি বা জালিয়াতি',
        'earnings' => 'আয়ের হিসাব',
        'dividend' => 'লভ্যাংশ',
        'ownership_change' => 'মালিকানা বদল',
        'price_sensitive' => 'দামে প্রভাব ফেলার খবর',
        'policy_or_economy' => 'নীতি বা অর্থনীতি',
        'market_move' => 'বাজারের নড়াচড়া',
        _ => 'অন্য খবর',
      };

  // Claude's opinion
  static const claudeLabel = 'Claude-এর মত, ভুল হতে পারে';
  static const claudeNote = 'Claude খবর পড়ে লিখেছে। Order বদলানোর ক্ষমতা তার নেই।';
  static String stance(String s) => switch (s) {
        'caution' => 'সাবধান',
        'favourable' => 'ভালো',
        _ => 'নিরপেক্ষ',
      };

  // Result
  static const resultTitle = 'পরীক্ষার ফল';
  static const strategyFailed = 'এই কৌশল এখনো পুরোনো দামের পরীক্ষায় পাস করেনি।';
  static const strategyPassed = 'এই কৌশল পুরোনো দামের পরীক্ষায় পাস করেছে।';
  static const startValue = 'শুরুর মূল্য';
  static const changeLabel = 'বদল';
  static const tradesLabel = 'কেনাবেচা';
  static const winsLabel = 'লাভে শেষ';
  static const biggestFall = 'সবচেয়ে বড় পতন';
  static const withNews = 'খবর সহ';
  static const withoutNews = 'খবর ছাড়া';
  static String paperDaysLine(int done, int need) => 'নকল টাকায় $done/$need দিন';
  static const noCurve = 'এখনো দেখানোর মতো হিসাব নেই।';

  // Safety
  static const safetyTitle = 'নিরাপত্তা';
  static const botCannotOrder = 'Bot নিজে order দিতে পারবে না';
  static String checksDone(int ok, int all) => '$allটা শর্তের $okটা পূরণ হয়েছে।';
  static const modeIs = 'এখন চলছে';
  static const modeAsked = 'চাওয়া হয়েছে';
  static String check(String id) => switch (id) {
        'backtest' => 'পুরোনো দামে পরীক্ষা',
        'paper_run' => 'নকল টাকায় পরীক্ষা',
        'client_approval' => 'আপনার লিখিত অনুমতি',
        'legal_opinion' => 'আইনজীবীর মত',
        'order_route' => 'Broker-এর order লাইন',
        'limits_armed' => 'ক্ষতির সীমা বসানো',
        _ => id,
      };
  static const checkOk = 'ঠিক আছে';
  static const checkNotYet = 'বাকি';
  static const lossLimit = 'ক্ষতির সীমা';
  static String dailyLoss(String pct) => 'এক দিনে $pct%';
  static const dailyLossHelp = 'কমলে সেদিন কেনা বন্ধ';
  static String totalLoss(String pct) => 'মোট $pct%';
  static const cannotChangeLimit = 'ক্ষতির সীমা app থেকে বদলানো যায় না।';

  // Capital limit
  static const capitalTitle = 'টাকার সীমা';
  static const capitalHelp = 'Bot এই বাজারে সর্বোচ্চ এত টাকা ব্যবহার করবে।';
  static const capitalNotSet = 'এখনো বসানো হয়নি';
  static const capitalUsed = 'এখন ব্যবহার হয়েছে';
  static const changeCapital = 'সীমা বদলান';
  static const newLimit = 'নতুন সীমা';
  static const showReview = 'দেখুন';
  static const reviewTitle = 'ঠিক আছে তো?';
  static const oldLimit = 'এখন';
  static const nextRunNote = 'পরের bot চলায় নতুন সীমা কাজ করবে।';
  static const lowerSellsNothing = 'সীমা কমালে কিছু বেচা হবে না, শুধু নতুন কেনা থামবে।';
  static const yesChange = 'হ্যাঁ, বদলান';
  static const noGoBack = 'না, ফিরে যান';
  static const limitChanged = 'সীমা বদলেছে';
  static const badAmount = 'টাকার অঙ্ক শূন্যের বেশি একটা সংখ্যা হতে হবে।';
  static const enterPassword = 'password লিখুন';

  // Dates
  static const _days = ['সোমবার', 'মঙ্গলবার', 'বুধবার', 'বৃহস্পতিবার', 'শুক্রবার', 'শনিবার', 'রবিবার'];
  static const _months = [
    'জানুয়ারি', 'ফেব্রুয়ারি', 'মার্চ', 'এপ্রিল', 'মে', 'জুন', 'জুলাই', 'আগস্ট', 'সেপ্টেম্বর', 'অক্টোবর', 'নভেম্বর', 'ডিসেম্বর',
  ];

  static String dateLine(DateTime d) => '${_days[d.weekday - 1]}, ${d.day} ${_months[d.month - 1]}';
  static String dayMonth(DateTime d) => '${d.day} ${_months[d.month - 1]}';
}
