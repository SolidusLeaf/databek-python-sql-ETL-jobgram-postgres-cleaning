"""Classify a vacancy into one broad professional field (IT, Business, Healthcare...).

The source has no category, so it is derived from keywords (Uzbek, English, transliterated
Russian). Role words ("sotuvchi" = seller) are checked before workplace words ("mebel" =
furniture), so "mebel sotuvchisi" (furniture seller) is Sales, not Manufacturing.
"""
import re
from collections import Counter
from typing import Iterable, Optional

IT, BUSINESS, SALES = "IT", "Business", "Sales & Customer Service"
PRODUCTION, CONSTRUCTION = "Manufacturing & Production", "Construction & Repair"
TRANSPORT, FOOD = "Transport & Logistics", "Hospitality & Food Service"
SERVICES, HEALTH = "Household & Personal Services", "Healthcare"
EDUCATION, MEDIA, AGRICULTURE = "Education", "Media & Design", "Agriculture"
OTHER, UNKNOWN = "Other", "Unknown"   # readable but no field recognised / no readable text
ALL_FIELDS = [IT, BUSINESS, SALES, PRODUCTION, CONSTRUCTION, TRANSPORT, FOOD, SERVICES, HEALTH,
              EDUCATION, MEDIA, AGRICULTURE, OTHER, UNKNOWN]

# Each entry is a regex for the START of a word, so "sotuv" also matches "sotuvchi",
# "sotuvchilar"... A trailing \b means the whole word. Order matters: first match wins.
ROLE_RULES = [
    (EDUCATION, r"o'?qituv|teacher|tutor|mentor|educat|tarbiya|repetitor|ustoz|pedagog|instructor|trener|trainer"
                r"|training spec|lecturer|metodist|kindergarten"),
    (HEALTH, r"hamshira|meditsin|nurse|doctor|doktor|shifokor|vrach|stomatolog|dentist|dental|farma|pharma|medic|tibb"
             r"|ginekolog|gynecolog|fizioterap|physio|ultrasound|laborant|sanitar|registratura|apteka|dorixona"
             r"|gastroent|[kc]osmetolog|pediatr|klinika|clinic|health"),
    # Dish washing / kitchen help must be caught before general cleaning.
    (FOOD, r"o?shpaz|oshpaz|povar|cook\b|cooks|chef|[ao]f+i[tisyc]+a?n|wait|barista|barmen"
           r"|barman|bartend|sala[td]|gamburg|shashlik|pitsa|pits+er|pizza|kitchen|oshxona|dishwash|pas+uda|posuda"
           r"|idish (?:tovoq )?yuv|[hx]ostes|room attend|fast.?food|ovqat tayyor|ovqatchi|food serv|food prep|catering|somsa|lavash|burger|sushi|kabob|xona bekasi"
           r"|hotel|mehmonxona|gornichna|hospitality|turizm|tourism|choyxona|run+er\b|ra[iy]?ner\b|zagatov"),
    (SERVICES, r"farr?[ao]sh|uborsh|uborka|clean|toz[ao]l|xona toz|housekeep|household|childcare|uy(?:ga)? [xh]izmat|uy ishlari|uy yumush|enaga|nanny|babysit|car ?wash|moyka"
               r"|moykachi|gilam yuv|kir yuv|xadimgar|mas+a[jg]|sartarosh|barber|hairdress|stilist|stylist|vizajist"
               r"|mani[kc]|beauty|lash tech|spa\b|go'zallik|ayollar masteri|soch\b|oxran|ohran|qorovul|qo'riq|security|guard|sidelka"),
    (SALES, r"s+otuv|sotuch|sotish|sotib|savdo|satiw|situv|s[ao]le?s|salesp|seller|prodav|proda[jz]|kas+ir|kassa|cashier|call|kol+ ?[cs]ent"
            r"|[ck]ol+ mark|promo[u]?ter|promoter|merch|distrib[iy'u]+tor|retail|shop assist|store (?:assoc|clerk|work|assist)"
            r"|customer|mijoz|support (?:agent|spec)|[kc]onsul?tant|real estate|ko'chmas mulk|dil+er|rieltor|realtor|broker|torg|targov|savdogar"
            r"|agent\b|agentlar|agentlik|agenti\b|account manag|client"),
    (IT, r"it\b|dastur|software|programm|program+ist|(?<!business )developer|front.?end|back.?end|full.?stack|devops|web|java|python|php\b"
         r"|flutter|android|ios\b|node|react|\.net\b|data (?:anal|eng|sci|base)|database|sql\b|qa\b|tester|system admin|sistem"
         r"|sysadmin|cyber|kiber|information tech|computer tech|network|tarmoq (?:mut|admin)|robotot|telekom|provayder|ui\b|ux\b|machine learning|ai\b"),
    (MEDIA, r"grafi[kc]|graphic|di[zs]ay?n[ei]r|designer|design|video|mobil[ao]?gr|montaj[yi]?or|foto|photo|content"
            r"|kontent|copywrit|kopirayt|journalis|jurnalis|editor|animator|motion|artist|musician|dj\b|dijey|model\b|modellar|aktyor|actor|blog"),
    (BUSINESS, r"bu[xh]gal|1c\b|inkas+ator|merketing|(?:computer|kompyuter) oper|bugal|bug'al|account|moliya|financ|audit|hisobchi|ekonom|econom|iqtisod|bank|kredit|marketing|marketolog"
               r"|marketer|smm|social media|targetolog|reklama|advertis|brand|public relat|hr\b|human res|recruit|rekrut|kadr"
               r"|yurist|lawyer|legal|jurist|sekretar|secretar|kotib|reception|resepsh|office|ofis|administra|adminstra|admin\b"
               r"|personal assist|shaxsiy yord|executive|project manag|product manag|business|biznes|community manag"
               r"|analyst|analitik|undirish"),
    (TRANSPORT, r"(?:avto|velo|skuter|moto)?kur[i'y]?[ey]r|courier|deliver|da?ostav|dasta[vf]|yetkaz|yetqaz|haydov|xaydov|driver|shaf[iy]?[oyu]+r|shof[iy]?[oyei]+r"
                r"|voditel|taksi|taxi|logist|d[ie]spe?[tc]*[ch]+er|dispatch|gru[zs]n?[ck]?h?ik|pagruz|pagrus|yuk (?:tash|ort|tush)|loader"
                r"|sklad|ombor|warehouse|forklift|kara ?chi|pochta|eksped|truck"),
    (CONSTRUCTION, r"qurilish|quruvchi|construct|santexnik|plumb|elektrik|electric|si?var|welder|payvand|malyar|bo'yoqchi"
                   r"|painter|montajchi|montajnik|ustanovk|o'rnatuvchi|install|gipsokarton|shtukatur|suvoqchi|kafel|plitka|g'isht ter"
                   r"|b[ei]ton|armatur|karkaz|kraska|builder|mechanic|me[xh]anik|mekhanik|avto ?elek|avtoserv|vulkaniz|slesar|locksmith|repair|remont|ta'mir|tuzatuvchi"
                   r"|konditsioner|razn[aio]*rab|rebar|santex|eshik|deraza|akfa|naklen?ka|arxitekt|architect|prorab|technician|texnik\b"),
    (PRODUCTION, r"t[iu]k+uv|tikuch|tikish|tailor|sewing|seamst|shvey|bi[ch]+uv|dazmol|(?:o|a)verlo[ck]|tr[iy]kotaj|weaver|shtamp|pechat|sh[uk]+urk|to'quv|to'qish|te[xk]s?til|garment|embroid"
                 r"|vishiv|[qk]ad[oe][qk]|up[ao]k[ao]v|pack|fasov|konditer|konditor|confection|qandolat|baker|no[nv]voy|non yop|xamir|pishiruv|pishiriq"
                 r"|duradgor|durodgor|carpenter|mebelchi|furniture|zborka|sborsh|assembl|zargar|jewel|stanok|machine|press|tokar|frezer"
                 r"|cutter|production|manufact|ishlab chiq|factory|bezak|qolip|sex+\b|sexiga|sehiga|tsex|seh\b|quality|sifat"
                 r"|texnolog|technolog|laminat|pilarama|upholster"),
    (AGRICULTURE, r"farm(?:er|ing)?\b|agricult|parnik|pomidor|baliqchilik|fermer|ferma|agronom|chorva|bog'bon|garden|teplitsa|issiqxona|dehqon|veterinar|qishloq xo'j|tovuq|parranda|mol boq"),
]
WORKPLACE_RULES = [  # weaker evidence: where or with what, not which role
    (FOOD, r"restora|restaur|kafe|cafe|bar\b|oziq|milliy taom|taom"),
    (SALES, r"d[ou]'?kon|magazin|market|supermarket|shop|store|butik"),
    (PRODUCTION, r"mebel|mebl|zavod|fabrik|factory|korxona ishch|kiyim|libos|ko'ylak|tort|shirinlik|plastik|plastmas|gilam"
                 r"|poyabzal|oyoq kiyim|paket|korobka|metal|toshlar"),
    (EDUCATION, r"maktab|school|o'quv markaz|bog'cha|ingliz tili|english"),
    (BUSINESS, r"men[ei]j[ei]r|men[ei]dj[ei]r|menegeri|manag|dire[kc]tor|rahbar|boshliq|supervis|supervayz|rop\b|assistant|consulting"),
]


def _compile(rules):
    return [(field, re.compile(rf"(?<![a-z'])(?:{pattern})")) for field, pattern in rules]


_RULES = _compile(ROLE_RULES) + _compile(WORKPLACE_RULES)


def classify(text: Optional[str]) -> Optional[str]:
    """Field of one short text (occupation or job title), or None if nothing matches."""
    if not isinstance(text, str):   # None or NaN
        return None
    lowered = text.casefold()
    return next((field for field, rx in _RULES if rx.search(lowered)), None)


def classify_many(texts: Iterable[str]) -> Optional[str]:
    """Majority vote over several texts; None without votes or when the top is tied."""
    votes = Counter(f for f in map(classify, texts) if f).most_common(2)
    if not votes or (len(votes) == 2 and votes[0][1] == votes[1][1]):
        return None
    return votes[0][0]
