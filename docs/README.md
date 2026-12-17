# أدلة بناء القدرة داخل منتج قائم

**هذه الوثائق ليست جزءًا من المهارة ولا تُحمَّل معها.**
المهارة نفسها في [`skills/fanni-boq-agent/`](../skills/fanni-boq-agent/) وتعمل داخل Claude مباشرة:
ترفع مخططًا فتحصل على جدول كميات وملف Excel.

هذا المجلد لفريق يريد بناء القدرة نفسها **داخل منصته**: واجهة، قاعدة بيانات، صلاحيات، تسعير تشغيلي.
المحتوى عام ومستقل عن أي منصة.

| الملف | المحتوى |
|---|---|
| [`01-system-discovery.md`](01-system-discovery.md) | فحص النظام القائم وجدول «يُعاد استخدامه / يُبنى» قبل كتابة سطر واحد |
| [`07-cost-control.md`](07-cost-control.md) | اثنتا عشرة قاعدة لضبط استهلاك الذكاء الاصطناعي: تخزين الاستخراج، حد لكل مهمة، إعادة تنزيل بلا استدعاء |
| [`08-assistant-integration.md`](08-assistant-integration.md) | دمج القدرة في مساعد ذكي موجود كأداة داخلية، بدل وكيل منفصل |
| [`09-ui-and-export.md`](09-ui-and-export.md) | جدول قابل للتحرير، وسم الحالات، التصدير، وسجل المراجعات |
| [`10-qa-tests.md`](10-qa-tests.md) | عشر حالات اختبار واقعية وقائمة تحقق قبل الإطلاق |

قواعد القياس والمعادلات **لا تُكرَّر هنا** — مصدرها الوحيد
[`references/04-measurement-conventions.md`](../skills/fanni-boq-agent/references/04-measurement-conventions.md)
ومعها المثال المحسوب في
[`references/05-worked-example.md`](../skills/fanni-boq-agent/references/05-worked-example.md).
ابنِ محركك ليطابقهما، واختبره بنفس الأرقام.
