"""Map Uzbek place names (cities, districts, markets) to one of the 14 official regions.

Tashkent city and Tashkent Region are separate regions. "Toshkent" alone means the city;
"Toshkent viloyati", "Toshkent tumani" or a place such as Chirchiq means the Region.
"""
import re
from typing import Optional

TASHKENT_CITY, TASHKENT_REGION = "Toshkent shahri", "Toshkent viloyati"
UNKNOWN, ABROAD = "Unknown", "Outside Uzbekistan"

# Lower-case word beginnings, so "chilonzor" also matches "chilonzorda". "_" = a space inside a name.
# Names that exist in several regions (Yangi bozor, Qorasuv, Bo'ston...) are left out on purpose.
PLACES = {
    TASHKENT_CITY:
        "chil[oa]n[zo]+r b[ei]kt[ei]mir mirobod mirabad mirzo_?ulug olm[ao]zor serg[ei]li sirg'?ali sh[ao]y[xh]+[ao]nto[xh][ou]r u[ch]+tepa "
        "yakk?a+_?sar[oa]y yashn[ao]+b[oa]d yu'?nusob[oa][dt] yunsobod yubusobod yunisobod yaqqasaroy yangihayot yangi_hayot novza chorsu q[ou]'?yliq qoraqamish qora_qamish "
        "alg[ao]ritm abu_sa[xh]iy ri[sz]oviy inde[xk]s?_bozor s[ei]bzor beshyog'?och beshog'?och malika o'?rikzor chuqursoy bodomzor "
        "yangi_toshmi tinchlik$ oybek buyuk_ipak m_?_?gorkiy maksim_gorkiy ttz kukcha ko'kcha farhod_bozor "
        "seoul_plaza parkent_bozor parkentskiy samarqand_darvoza samarqand_pitak ipodrom xadra sha[hx]riston next_mall qatortol",
    TASHKENT_REGION:
        "angren olmaliq almalik chirchi[qk] o[xh]angaron axangaran nurafshon to'ytepa yangi_?yo'?l yangiyul keles zang[io]+_?o?t[ao]? olim_polvon olin_polvon erkin(?:$|_posti|_qfy) namdanak "
        "qibray parkent(?!ski|_bozor) piskent bo'stonliq g'?azalkent chinoz oqqo'?r[gq]'?on bo'ka nazarbe[kg] eshonguz[ao]r ko'ksaroy bekobod",
    "Andijon viloyati":
        "andijon asaka(?!_?bank) sha[xh]rixon xonobod qo'rg'ontepa marhamat bul[oa]qboshi izboskan jal[ao]quduq oltinko'l paxtaobod "
        "ulug'nor xo'jaobod khujayobod",
    "Buxoro viloyati":
        "buxoro bu[xh]ara g'ijduvon gijduvon kogon romitan jondor qorako'?l(?:$|_tuman) peshku shofirkon vobkent qorovulbozor",
    "Farg'ona viloyati":
        "farg'?on fergana qo'?qon marg'?ilon mag'?ilon quva quvasoy oltiariq rishton buvayda dang'ara bag'dod beshariq uchko'prik "
        "toshloq yozyovon",
    "Jizzax viloyati": "jizza[xh] g'allaorol zomin do'stlik_tuman paxtakor forish baxmal mirzacho'l zarbdor",
    "Xorazm viloyati":
        "[xh]orazm urg[ae]n[cj]h? urgach xiva xonqa haz[ao]rasp bog'ot_? bogot gurlan gurlen qo'?shko'?pir koshkopir shovot yangi?ariq yangarq "
        "tuproqqal'?a pitnak",
    "Namangan viloyati":
        "namangan chust kosonsoy chorto[qg] uchqo'rg'on to'raqo'rg'on turaqorgon mingbuloq uychi yangiqo'rg'on",
    "Navoiy viloyati": "navoi zarafshon karmana qiziltepa nurota uchquduq xatirchi navbahor_tuman konimex",
    "Qashqadaryo viloyati":
        "qashqadaryo qarshi(?!si) karshi sha[xh]risabz kitob(?:$|_tuman|_dehqon) koson_? chiroqchi yakkabog' g'uzor dehqonobod kasbi_tuman mirishkor muborak "
        "qamashi beshkent",
    "Qoraqalpog'iston Respublikasi":
        "qoraqalpo nukus nukis beruniy t[ou]'?rtko'?l turtkul qo'?n?g'ir+[oa] kungirad xo'jayli chimboy mo'ynoq ellikqal'a taxiatosh",
    "Samarqand viloyati":
        "samarqan samarkan urgut kattaqo'?rg'on ishtixon payariq bulung'ur jomboy nurobod oqdaryo pastdarg'om narpay toyloq",
    "Sirdaryo viloyati": "sirdaryo guliston yangiyer boyovut sardoba xovos mirzaobod sayxunobod",
    "Surxondaryo viloyati":
        "surxond surxon termiz denov sho'rchi jarqo'?rg'?on qumqo'?rg'?on boysun sherobod_tuman angor muzrabot sariosiyo oltinsoy bandixon",
}
_RULES = [(region, re.compile(r"(?<![a-z'])(?:" + names.replace(" ", "|").replace("_", "[ .-]") + ")"))
          for region, names in ((r, " ".join(n.split())) for r, n in PLACES.items())]
_REGION_WORDING = re.compile(r"(?<![a-z'])t[oa]sh?kent\W*(?:v[ie]l|obl|region|tuman)|(?:yuqori|o'?rta|urta|quyi|yuqor)\s*chirchi[qk]")
_CITY_AND_REGION = re.compile(r"t[oa]sh?kent\W*(?:sh\w*\W*)?(?:va|and|,)?\s*t[oa]sh?kent\W*(?:v[ie]l|region)")   # both named
_TASHKENT = re.compile(r"(?<![a-z'])t[oa]'?s[hx]?'?ken?t")
# Streets and metro stations are named after other places: "Beruniy metro", "Farg'ona yo'li".
_NAMED_AFTER = re.compile(
    r"(?:a\w*\.? ?)?[\w']+\s+(?:shoh ?)?(?:metro|ko'?cha|k[ou]'?ch|street|st\b|yo'l[iy]|yuli|prospekt|shoh ?ko)\w*|alisher navoi\w*")


def find_region(text: Optional[str]) -> Optional[str]:
    """Region of a place description, or None when nothing (or two rival regions) is found."""
    if not isinstance(text, str):
        return None
    key = text.casefold()
    if _CITY_AND_REGION.search(key):
        return None
    if _REGION_WORDING.search(key):
        return TASHKENT_REGION
    # Remove what is known to be in the city, then street names, so that "Samarqand darvoza"
    # (a Tashkent market) or "Farg'ona yo'li" (a street) does not count as another region.
    rest, in_city = _RULES[0][1].subn(" ", key)
    rest = _NAMED_AFTER.sub(" ", rest)
    found = {region for region, rx in _RULES[1:] if rx.search(rest)}
    if in_city:
        found.add(TASHKENT_CITY)
    if len(found) == 1:
        return found.pop()
    # Weak evidence, used only when nothing better is found. Tashkent alone has a metro.
    if not found and (_TASHKENT.search(rest) or "metro" in key):
        return TASHKENT_CITY
    return None


_REGION_ONLY = re.compile(r"(?:^|\s)(?:vil|viloyati?)$|^(?:xorazm|qashqadaryo|surxondaryo|sirdaryo|qoraqalpog'iston|vodiy)$")


def split_region_city(city: str, address: Optional[str]) -> tuple:
    """(region, city) of a vacancy in Uzbekistan. The city decides, the address refines it.

    Many posts say just "Toshkent" for a job in Tashkent Region ("Zangiota tumani, Nazarbek").
    For that one vague value a more precise address wins, and the wrong city is dropped.
    """
    by_city, by_address = find_region(city), find_region(address)
    if city.casefold() == "toshkent" and by_address == TASHKENT_REGION:
        return TASHKENT_REGION, UNKNOWN
    if _REGION_ONLY.search(city.casefold()):      # "Xorazm" is a region, not a city
        city = UNKNOWN
    return by_city or by_address or UNKNOWN, city
