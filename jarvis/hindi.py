"""Hindi support: instant Hindi/Hinglish commands, Hindi app names and Hindi replies for them."""
import re

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# How Whisper usually writes app names in Devanagari -> English app name
APP_NAMES = {
    "क्रोम": "chrome", "गूगल क्रोम": "chrome", "सफारी": "safari", "स्पॉटिफाई": "spotify", "स्पोटिफाई": "spotify",
    "नोट्स": "notes", "कैलकुलेटर": "calculator", "व्हाट्सएप": "whatsapp", "व्हाट्सऐप": "whatsapp",
    "टर्मिनल": "terminal", "फाइंडर": "finder", "सेटिंग्स": "settings", "सेटिंग": "settings",
    "म्यूजिक": "music", "म्यूज़िक": "music", "मेल": "mail", "कैलेंडर": "calendar", "फोटोज": "photos",
    "फ़ोटोज़": "photos", "रिमाइंडर": "reminders", "मैसेज": "messages", "मैसेजेस": "messages", "ज़ूम": "zoom",
    "जूम": "zoom", "स्लैक": "slack", "वीएस कोड": "vscode", "विज़ुअल स्टूडियो कोड": "vscode", "एक्सेल": "excel",
    "वर्ड": "word", "पावरपॉइंट": "powerpoint", "टेलीग्राम": "telegram", "डिस्कॉर्ड": "discord",
    "फेसटाइम": "facetime", "मैप्स": "maps", "प्रीव्यू": "preview", "ऐप स्टोर": "app store",
}
SITES = {"यूट्यूब": "youtube.com", "youtube": "youtube.com", "गूगल": "google.com", "जीमेल": "gmail.com",
         "gmail": "gmail.com", "इंस्टाग्राम": "instagram.com", "फेसबुक": "facebook.com"}


def app_name(spoken):
    s = spoken.strip()
    return APP_NAMES.get(s, s)


V = r"(?:आवाज़|आवाज|आवाज़|वॉल्यूम|वोल्यूम|volume|awaaz|awaz|aawaz)"
MUSIC = r"(?:गाना|गाने|म्यूजिक|म्यूज़िक|संगीत|music|gaana|gana|song)"
DO = r"(?:करो|कर दो|करें|कीजिए|कर दीजिए|karo|kar do|kardo)"
OPEN = r"(?:खोलो|खोल दो|खोलिए|खोलें|खोलना|kholo|khol do|open karo)"
CLOSE = r"(?:बंद करो|बंद कर दो|बंद कीजिए|बंद करें|band karo|band kar do)"
ON = r"(?:चालू|ऑन|on|chalu)"
OFF = r"(?:बंद|ऑफ|off|band)"
SETTING = {"वाईफाई": "wifi", "वाई-फाई": "wifi", "वाई फाई": "wifi", "wifi": "wifi", "ब्लूटूथ": "bluetooth",
           "bluetooth": "bluetooth", "डार्क मोड": "dark_mode", "dark mode": "dark_mode"}
SET = "(" + "|".join(map(re.escape, SETTING)) + ")"


def _timer(m):
    n = int(m.group(1))
    mult = 3600 if re.match(r"घंट|ghant", m.group(2)) else 1 if re.match(r"सेकंड|second", m.group(2)) else 60
    return "set_timer", {"seconds": n * mult}


def _open(m):
    name = m.group(1).strip()
    if name in SITES:
        return "open_url", {"url": SITES[name]}
    if name in APP_NAMES or not DEVANAGARI.search(name):
        return "open_app", {"app": app_name(name)}
    return None  # unknown Hindi words: let the LLM work it out


def _close(m):
    name = m.group(1).strip()
    if name in APP_NAMES or not DEVANAGARI.search(name):
        return "quit_app", {"app": app_name(name)}
    return None


RULES = [
    (rf"^(?:समय क्या (?:है|हुआ है)|कितने बजे (?:हैं|है)|टाइम क्या (?:है|हुआ)|time kya (?:hai|hua)|kitne baje (?:hain|hai))$",
     lambda m: ("system_info", {"what": "time"})),
    (r"^(?:आज (?:की )?(?:तारीख|डेट)(?: क्या है)?|आज क्या तारीख है|आज कौन सा दिन है|aaj (?:ki )?date (?:kya hai)?)$",
     lambda m: ("system_info", {"what": "date"})),
    (r"^(?:मेरी )?(?:बैटरी|battery)(?: कितनी (?:है|बची है|बाकी है)| kitni hai)?$",
     lambda m: ("system_info", {"what": "battery"})),
    (rf"^{V} (?:को )?(\d+)\s*(?:%|प्रतिशत|परसेंट|percent)?\s*(?:पर |पे |par |pe )?{DO}$",
     lambda m: ("volume", {"action": "set", "level": int(m.group(1))})),
    (rf"^{V} (?:बढ़ाओ|बढ़ा दो|बढ़ाइए|तेज़ करो|तेज करो|ज़्यादा करो|badhao|badha do|tez karo)$", lambda m: ("volume", {"action": "up"})),
    (rf"^{V} (?:कम करो|कम कर दो|कम कीजिए|धीमी करो|धीरे करो|kam karo|kam kar do)$", lambda m: ("volume", {"action": "down"})),
    (rf"^{V} {CLOSE}$|^म्यूट {DO}$|^mute karo$", lambda m: ("volume", {"action": "mute"})),
    (rf"^{V} (?:वापस )?{ON} {DO}$|^अनम्यूट {DO}$", lambda m: ("volume", {"action": "unmute"})),
    (rf"^{MUSIC} (?:चलाओ|चला दो|बजाओ|बजा दो|चालू करो|लगाओ|chalao|chala do|bajao|lagao)$", lambda m: ("media_control", {"action": "play"})),
    (rf"^{MUSIC} (?:रोको|रोक दो|बंद करो|बंद कर दो|पॉज़ करो|पॉज करो|roko|rok do|band karo)$", lambda m: ("media_control", {"action": "pause"})),
    (rf"^(?:अगला|अगले) {MUSIC}(?: चलाओ| लगाओ)?$|^agla (?:gaana|gana|song)$", lambda m: ("media_control", {"action": "next"})),
    (rf"^(?:पिछला|पिछले) {MUSIC}(?: चलाओ| लगाओ)?$", lambda m: ("media_control", {"action": "previous"})),
    (rf"^{SET} (?:को )?{ON} {DO}$", lambda m: ("toggle_setting", {"setting": SETTING[m.group(1)], "state": "on"})),
    (rf"^{SET} (?:को )?{OFF} {DO}$|^{SET} (?:को )?{OFF} कर दो$", lambda m: ("toggle_setting", {"setting": SETTING[m.group(1) or m.group(2)], "state": "off"})),
    (r"^(?:एक )?(?:स्क्रीनशॉट|screenshot) (?:लो|ले लो|लीजिए|lo|le lo)$", lambda m: ("screenshot", {})),
    (rf"^(?:स्क्रीन|लैपटॉप|कंप्यूटर|मैक|screen|laptop) (?:को )?(?:लॉक|lock) {DO}$", lambda m: ("power", {"action": "lock"})),
    (r"^(.+?) (?:यूट्यूब|youtube) (?:पर|पे|par|pe) (?:चलाओ|लगाओ|सर्च करो|खोजो|ढूंढो|दिखाओ|chalao|lagao|search karo|dikhao)$",
     lambda m: ("web_search", {"query": m.group(1), "site": "youtube"})),
    (r"^(.+?) (?:गूगल|google) (?:पर|पे|par|pe) (?:सर्च करो|खोजो|ढूंढो|search karo|dhundo)$",
     lambda m: ("web_search", {"query": m.group(1)})),
    (r"^(\d+) (मिनट|सेकंड|घंटे|घंटा|minute|second|ghante)(?: का| ka)? (?:टाइमर|timer)(?: लगाओ| लगा दो| सेट करो| lagao)?$", _timer),
    (rf"^(.{{2,30}}?) (?:ऐप |app )?{OPEN}$", _open),
    (rf"^(.{{2,30}}?) (?:ऐप |app )?{CLOSE}$", _close),
]
COMPILED = [(re.compile(p, re.I), h) for p, h in RULES]


def normalize(text):
    t = text.strip().lower().translate(DIGITS)
    t = re.sub(r"^(हे |हाय )?(जार्विस|जारविस)[,.!।]?\s*", "", t)
    t = re.sub(r"^(प्लीज़?|कृपया)\s+", "", t)
    t = re.sub(r"\s*(प्लीज़?|please|जी)$", "", t)
    t = re.sub(r"[.!?।]+$", "", t)
    return re.sub(r"\s+", " ", t).strip()


def match(text):
    t = normalize(text)
    if re.search(r"(?:^|\s)(और|फिर|उसके बाद|aur|phir|fir)(?:\s|$)", t):
        return None  # multi-part request -> LLM
    for rx, handler in COMPILED:
        m = rx.match(t)
        if m:
            return handler(m)
    return None
