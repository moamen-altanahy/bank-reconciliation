/* The app is written in English. This file carries its Arabic, so the page can switch to Arabic from
   the button in the corner and come back: the rule for every app in the portfolio. English stays the
   source; nothing here changes what the API returns, and references, amounts, dates and the engine's
   own reason text stay exactly as they are. */
(function () {
  var WORDS = [
    ["reconciliation workspace", "مساحة عمل للمطابقة"],
    ["Workspace", "مساحة العمل"],
    ["Case study", "دراسة الحالة"],
    ["API docs", "توثيق الواجهة"],
    ["Code", "الشيفرة"],
    ["Run reconciliation", "شغّل المطابقة"],
    ["Three sources. One answer.", "ثلاثة مصادر. إجابة واحدة."],
    ["A bank statement, a sales ledger and a payments export, matched line by line. Every difference is classified, explained in plain English, and given the accounting action that closes it.", "كشف بنك ودفتر مبيعات وتصدير تحصيل، تُطابق سطرا بسطر. كل فرق يُصنَّف، ويُشرح بعبارة واضحة، ويُرفق به الإجراء المحاسبي الذي يغلقه."],
    ["Upload my own CSVs", "ارفع ملفات CSV خاصة بي"],
    ["Run reconciliation works here: it reconciles the seeded sample in a preview and writes nothing to the shared database. Uploading your own files needs an API key, which is what keeps the write endpoints from being filled by bots.", "زر التشغيل يعمل هنا: يطابق العينة المزروعة في معاينة ولا يكتب شيئا في قاعدة البيانات المشتركة. أما رفع ملفاتك فيحتاج مفتاح واجهة، وهو ما يمنع امتلاء نقاط الكتابة بالروبوتات."],
    ["Read the case study", "اقرأ دراسة الحالة"],
    ["How the money reconciles", "كيف تتطابق الأموال"],
    ["Discrepancies by type", "الفروق حسب النوع"],
    ["Discrepancies", "الفروق"],
    ["Matched pairs", "أزواج متطابقة"],
    ["Source rows", "صفوف المصادر"],
    ["All severities", "كل الدرجات"],
    ["High", "عالية"],
    ["Medium", "متوسطة"],
    ["Low", "منخفضة"],
    ["Info", "معلومة"],
    ["Any status", "أي حالة"],
    ["Open", "مفتوح"],
    ["Resolved", "مغلق"],
    ["Accepted", "مقبول"],
    ["All types", "كل الأنواع"],
    ["Export CSV", "تصدير CSV"],
    ["Severity", "الدرجة"],
    ["Type", "النوع"],
    ["Reference", "المرجع"],
    ["Reason", "السبب"],
    ["Amount (EGP)", "المبلغ (ج.م)"],
    ["Status", "الحالة"],
    ["No discrepancies match these filters.", "لا توجد فروق تطابق هذه المرشحات."],
    ["Confidence", "الثقة"],
    ["Bank line", "سطر البنك"],
    ["Payment", "الدفعة"],
    ["Invoice", "الفاتورة"],
    ["Bank statement", "كشف البنك"],
    ["Sales ledger", "دفتر المبيعات"],
    ["Payments export", "تصدير التحصيل"],
    ["Synthetic data.", "بيانات اصطناعية."],
    ["The sample ledger is invented: fictional companies, generated amounts, planted discrepancies. No client data is used anywhere in this tool.", "دفتر العينة مؤلَّف: شركات خيالية، ومبالغ مولَّدة، وفروق مزروعة. ولا تُستخدم بيانات أي عميل في هذا الأداة."],
    ["Built by", "من بناء"],
    ["API", "الواجهة"],
    ["CI metrics", "مقاييس التكامل"],
    ["Upload your own period", "ارفع فترتك"],
    ["Three CSVs. Column names are matched loosely (date / description / reference / amount, and credit+debit works too). Max 5 MB and 50,000 rows per file.", "ثلاثة ملفات CSV. تُطابق أسماء الأعمدة بمرونة (التاريخ / البيان / المرجع / المبلغ، ويعمل أيضا مدين+دائن). الحد 5 ميجابايت و50,000 صف لكل ملف."],
    ["Label", "التسمية"],
    ["Cancel", "إلغاء"],
    ["Reconcile", "طابق"],
    ["case study", "دراسة الحالة"],
    ["Case study · reconciliation tool", "دراسة الحالة · أداة مطابقة"],
    ["Three sources, one answer: closing a month of receivables in seconds instead of a day.", "ثلاثة مصادر وإجابة واحدة: إغلاق شهر من المديونيات في ثوان بدل يوم."],
    ["Accountants do not struggle to find money. They struggle to prove that every pound in the bank is explained by something in the ledger. This tool does that proof line by line, and hands back the short list of things that are genuinely wrong.", "لا يعاني المحاسبون في العثور على المال، بل في إثبات أن كل جنيه في البنك يفسره شيء في الدفتر. وهذه الأداة تقوم بذلك الإثبات سطرا بسطر، وتعيد قائمة قصيرة بما هو خطأ فعلا."],
    ["The problem", "المشكلة"],
    ["What the tool does", "ما تفعله الأداة"],
    ["Rule", "القاعدة"],
    ["What it matches on", "على ماذا تطابق"],
    ["What it reports", "بماذا تبلّغ"],
    ["bank lines", "سطور بنك"],
    ["matched", "مطابق"],
    ["unaccounted", "بلا تفسير"],
    ["Unaccounted", "بلا تفسير"],
    ["Open value", "القيمة المفتوحة"],
    ["Matched", "مطابق"],
    ["Bank lines", "سطور البنك"],
    ["every bank line explained", "كل سطر بنك مفسَّر"],
    ["high + medium severity", "درجة عالية + متوسطة"],
    ["of 113 lines, 108 three-way", "من 113 سطرا، 108 ثلاثية"],
    ["Bank statement, net movement", "كشف البنك، صافي الحركة"],
    ["Collections recorded", "تحصيلات مسجلة"],
    ["Provider fees recorded", "عمولات المزوّد المسجلة"],
    ["Cash difference (bank – collections + fees)", "فرق النقد (البنك – التحصيل + العمولات)"],
    ["Invoiced in the period", "المفوتر في الفترة"],
    ["Open discrepancy value", "قيمة الفروق المفتوحة"],
    ["Missing payment", "دفعة مفقودة"],
    ["Bank fee deducted", "عمولة بنك مخصومة"],
    ["Duplicate bank line", "سطر بنك مكرر"],
    ["Duplicate payment", "دفعة مكررة"],
    ["Invoice not in ledger", "فاتورة ليست في الدفتر"],
    ["Overpayment", "دفعة زائدة"],
    ["Payment not on statement", "دفعة ليست في الكشف"],
    ["Reference missing", "مرجع مفقود"],
    ["Rounding difference", "فرق تقريب"],
    ["Timing difference", "فرق توقيت"],
    ["Underpayment", "دفعة ناقصة"],
    ["Unidentified receipt", "إيصال غير معروف"],
    ["Unrecorded bank charge", "مصروف بنكي غير مسجل"]
  ];
  WORDS.sort(function (a, b) { return b[0].length - a[0].length; });
  var TABLE = {};
  // Lines built with numbers in them, matched in parts.
  var PARTS = [
    [' open · ', ' مفتوح · '],
    [' resolved ', ' مغلق '],
    [' three-way', ' ثلاثية'],
    ['Cash difference (bank − collections + fees)', 'فرق النقد (البنك − التحصيل + العمولات)'],
  ];
  WORDS.forEach(function (p) { TABLE[p[0]] = p[1]; });

  var LANG = 'en';
  try { LANG = localStorage.getItem('mizan_lang') === 'ar' ? 'ar' : 'en'; } catch (e) {}

  function translate(text) {
    var key = text.trim();
    if (TABLE[key]) return text.replace(key, TABLE[key]);
    var out = text;
    for (var i = 0; i < PARTS.length; i++) {
      if (out.indexOf(PARTS[i][0]) !== -1) out = out.split(PARTS[i][0]).join(PARTS[i][1]);
    }
    return out;
  }

  window.mizanT = translate;

  function walk(node) {
    if (node.nodeType === 3) {
      var t = node.nodeValue;
      if (!t || !/[A-Za-z]/.test(t)) return;
      var next = translate(t);
      if (next !== t) node.nodeValue = next;
      return;
    }
    if (node.nodeType !== 1) return;
    if (node.tagName === 'SCRIPT' || node.tagName === 'STYLE') return;
    for (var i = 0; i < node.childNodes.length; i++) walk(node.childNodes[i]);
    ['placeholder', 'title', 'aria-label'].forEach(function (attr) {
      if (node.hasAttribute && node.hasAttribute(attr)) {
        var v = node.getAttribute(attr);
        if (v) node.setAttribute(attr, translate(v));
      }
    });
  }

  function toggle() {
    try { localStorage.setItem('mizan_lang', LANG === 'en' ? 'ar' : 'en'); } catch (e) {}
    location.reload();
  }

  function start() {
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'lang-toggle';
    btn.textContent = LANG === 'en' ? 'العربية' : 'English';
    btn.setAttribute('lang', LANG === 'en' ? 'ar' : 'en');
    btn.style.cssText = 'position:fixed;bottom:14px;inset-inline-end:14px;z-index:2147483001;' +
      'background:#0f766e;border:1px solid #ffffff88;color:#fff;padding:6px 12px;border-radius:6px;' +
      'cursor:pointer;font:inherit;font-size:13px;box-shadow:0 2px 10px rgba(0,0,0,.18)';
    btn.addEventListener('click', toggle);
    document.body.appendChild(btn);
    document.documentElement.lang = LANG === 'ar' ? 'ar' : 'en';
    document.documentElement.dir = LANG === 'ar' ? 'rtl' : 'ltr';
    // Next.js owns the <html> attributes, so the layer puts them back if a render drops them.
    var root = document.documentElement;
    var want = { lang: root.lang, dir: root.dir };
    new MutationObserver(function () {
      if (root.lang !== want.lang) root.lang = want.lang;
      if (root.dir !== want.dir) root.dir = want.dir;
    }).observe(root, { attributes: true, attributeFilter: ['lang', 'dir'] });
    if (LANG !== 'ar') return;

    walk(document.body);
    document.title = translate(document.title);
    // The page fills its tables from the API after load, so the layer keeps watching for new text.
    new MutationObserver(function (records) {
      records.forEach(function (r) {
        for (var i = 0; i < r.addedNodes.length; i++) walk(r.addedNodes[i]);
        if (r.type === 'characterData') walk(r.target);
      });
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
