# -*- coding: utf-8 -*-
"""v499: قاموس أسماء عراقية للترجمة الإنكليزية. أي تصحيح من الإعدادات يبقى له الأولوية."""
_RAW = """
عبدالله=Abdullah عبدالرحمن=Abdulrahman عبدالرحيم=Abdulraheem عبدالحسين=Abdulhussein عبدالحسن=Abdulhassan
عبدالعباس=Abdulabbas عبدالكريم=Abdulkareem عبدالرضا=Abdulridha عبدالامير=Abdulameer عبدعلي=Abdali
عبدالزهرة=Abdulzahra عبدالزهره=Abdulzahra عبدالساده=Abdulsada عبدالسادة=Abdulsada عبدالمهدي=Abdulmahdi
عبدالجبار=Abduljabbar عبدالستار=Abdulsattar عبدالقادر=Abdulqadir عبدالعزيز=Abdulaziz عبدالمحسن=Abdulmuhsin
عبدالنبي=Abdulnabi عبدالصاحب=Abdulsahib عبدالواحد=Abdulwahid عبدالرزاق=Abdulrazzaq عبدالكاظم=Abdulkadhim
زينالعابدين=Zainalabideen نورالهدى=Noor_Alhuda ضياءالدين=Dhiaaldeen علاءالدين=Alaaldeen صلاحالدين=Salahaldeen
محمد=Mohammed احمد=Ahmed علي=Ali حسين=Hussein حسن=Hassan عباس=Abbas كاظم=Kadhim جواد=Jawad مهدي=Mahdi
صادق=Sadiq باقر=Baqir رضا=Ridha موسى=Mousa عيسى=Issa يوسف=Yousif يعقوب=Yaqoub ابراهيم=Ibrahim اسماعيل=Ismail
مصطفى=Mustafa مرتضى=Murtadha مجتبى=Mujtaba منتظر=Muntadher كرار=Karrar سجاد=Sajjad حيدر=Haider امير=Ameer
عمار=Ammar ياسر=Yasser ياسين=Yaseen طه=Taha صالح=Salih جاسم=Jasim ماجد=Majid رعد=Raad سعد=Saad
ستار=Sattar جبار=Jabbar فاضل=Fadhil عادل=Adil عقيل=Aqeel حميد=Hameed مجيد=Majeed رشيد=Rasheed سعيد=Saeed
كريم=Kareem رحيم=Raheem سليم=Saleem سلمان=Salman سليمان=Sulaiman شاكر=Shakir ناصر=Nasser نعمة=Nima نعمه=Nima
هادي=Hadi مهند=Muhannad ليث=Laith اسامة=Osama اسامه=Osama قيس=Qais غسان=Ghassan قاسم=Qasim هاشم=Hashim
هيثم=Haitham وسام=Wissam وائل=Wael رائد=Raed قصي=Qusay عدي=Uday احسان=Ihsan اياد=Ayad اياد=Ayad نزار=Nizar
صباح=Sabah عماد=Imad جمال=Jamal كمال=Kamal فيصل=Faisal فلاح=Falah نجم=Najm شهاب=Shihab حمزة=Hamza حمزه=Hamza
مسلم=Muslim ميثم=Maitham اكرم=Akram انمار=Anmar بسام=Bassam ثائر=Thaer حاتم=Hatim خضير=Khudhair
خضر=Khudhur عبيد=Obaid مطشر=Mutashar شمخي=Shamkhi عجيل=Ajeel فرحان=Farhan لفتة=Lafta لفته=Lafta
زهراء=Zahraa فاطمة=Fatima فاطمه=Fatima زينب=Zainab رقية=Ruqaya رقيه=Ruqaya سكينة=Sakina سكينه=Sakina
حوراء=Hawraa كوثر=Kawthar ضحى=Duha هدى=Huda نرجس=Narjis ام=Um مروة=Marwa مروه=Marwa صفا=Safa صفاء=Safaa
اسراء=Israa الاء=Alaa علاء=Alaa رسل=Rusul تبارك=Tabarak بنين=Baneen زهور=Zuhoor سعاد=Suad سهام=Siham
نادية=Nadia ناديه=Nadia هناء=Hanaa سناء=Sanaa وفاء=Wafaa انتصار=Intisar ابتهال=Ibtihal اخلاص=Ikhlas
امال=Amal كريمة=Kareema كريمه=Kareema حميدة=Hameeda حميده=Hameeda صبيحة=Sabeeha صبيحه=Sabeeha
بشرى=Bushra رواء=Rawaa ريام=Riyam رند=Rand شهد=Shahad ميس=Mays هالة=Hala هاله=Hala ساره=Sara سارة=Sara
"""
NAMES = {}
for _p in _RAW.split():
    _a, _e = _p.split("=", 1)
    NAMES[_a] = _e.replace("_", " ")

_COMPOUND_TAILS = ("الله", "الدين", "الهدى", "العابدين")


def join_compounds(name):
    """يوحّد: عبد الله → عبدالله، نور الهدى → نورالهدى، ويحذف التشكيل."""
    name = "".join(c for c in (name or "") if not ("\u064b" <= c <= "\u0652" or c == "\u0640"))
    words = name.split()
    out, i = [], 0
    while i < len(words):
        w = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else ""
        pair = w + nxt
        plain = pair.replace("أ", "ا").replace("إ", "ا")
        if nxt and (plain in NAMES) and (w == "عبد" or nxt in _COMPOUND_TAILS):
            out.append(plain)
            i += 2
            continue
        out.append(w)
        i += 1
    return " ".join(out)

for _p in """الساعدي=Al-Saadi الربيعي=Al-Rubaie الزبيدي=Al-Zubaidi الموسوي=Al-Mousawi الحسيني=Al-Husseini
الياسري=Al-Yasiri الكناني=Al-Kinani اللامي=Al-Lami العتابي=Al-Attabi الشمري=Al-Shammari الجبوري=Al-Jubouri
الدليمي=Al-Dulaimi العبيدي=Al-Obaidi التميمي=Al-Tamimi الخفاجي=Al-Khafaji السراي=Al-Sarai البدري=Al-Badri
الواسطي=Al-Wasiti الغرباوي=Al-Gharbawi الزيدي=Al-Zaidi العكيلي=Al-Ugaili المالكي=Al-Maliki السوداني=Al-Sudani""".split():
    _a, _e = _p.split("=", 1)
    NAMES[_a] = _e
