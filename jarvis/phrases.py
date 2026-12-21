"""Turns plain tool results into warm, varied, human-sounding replies (English and Hindi)."""
import random
import re

# pattern on the English tool result -> (English options, Hindi options). Groups are reused as \1, \2.
RULES = [
    (r"^Opening (.+)\.$",
     ["Sure, one sec... okay, \\1's opening.", "Yep, opening \\1 for you.", "Alright... \\1, coming right up.",
      "Okay, opening \\1."],
     ["हाँ जी, एक सेकंड... लीजिए, \\1 खुल गया।", "जी, अभी खोलती हूँ... लीजिए, \\1 खुल गया।",
      "ठीक है, \\1 खोल रही हूँ।", "बिल्कुल... \\1 खुल रहा है।"]),
    (r"^Closing (.+)\.$",
     ["Okay, closing \\1.", "Done, \\1's closed.", "Sure... \\1 is closed now."],
     ["ठीक है, \\1 बंद कर दिया।", "जी, \\1 बंद कर रही हूँ।"]),
    (r"^(.+) isn't running\.$",
     ["Hmm, looks like \\1 isn't even open right now.", "Oh, \\1 isn't running at the moment."],
     ["अरे, \\1 तो अभी खुला ही नहीं है।", "हम्म, \\1 अभी चल ही नहीं रहा।"]),
    (r"^I couldn't find an application called (.+)\.$",
     ["Hmm, I couldn't find an app called \\1. Is it installed?", "Sorry, I don't see any app named \\1 here."],
     ["हम्म, मुझे \\1 नाम का कोई ऐप नहीं मिला। क्या वो इंस्टॉल है?"]),
    (r"^Volume set to (\d+) percent\.$",
     ["Done, volume's at \\1 now.", "Okay... set it to \\1 percent.", "There you go, \\1 percent."],
     ["हो गया, आवाज़ \\1 पर कर दी।", "ठीक है... आवाज़ अब \\1 प्रतिशत है।"]),
    (r"^Volume is at (\d+) percent\.$",
     ["It's at \\1 percent right now."], ["अभी आवाज़ \\1 प्रतिशत पर है।"]),
    (r"^Muted\.$", ["Okay, muted.", "Done, it's on mute."], ["ठीक है, म्यूट कर दिया।", "लीजिए, आवाज़ बंद।"]),
    (r"^Sound is back on\.$", ["Okay, sound's back on.", "Unmuted."], ["आवाज़ वापस आ गई।"]),
    (r"^It's (\d{1,2}):(\d{2}) ([AP]M)\.$", "TIME", "TIME"),
    (r"^Today is (.+)\.$", ["Today's \\1.", "It's \\1 today."], ["आज \\1 है।"]),
    (r"^Battery is at (\d+) percent and charging\.$",
     ["You're at \\1 percent, and it's charging, so you're good.", "Battery's at \\1 percent... and it's charging."],
     ["बैटरी अभी \\1 प्रतिशत है, और चार्ज भी हो रही है, तो टेंशन मत लीजिए।", "\\1 प्रतिशत है, और चार्ज हो रही है।"]),
    (r"^Battery is at (\d+) percent.*\.$",
     ["You've got \\1 percent left.", "Battery's at \\1 percent right now."],
     ["बैटरी अभी \\1 प्रतिशत है।", "अभी \\1 प्रतिशत बैटरी बची है।"]),
    (r"^Playing\.$", ["Okay, music's on.", "Here we go."], ["लीजिए, गाना चालू।", "ठीक है, गाना चला दिया।"]),
    (r"^Paused\.$", ["Paused.", "Okay, paused it."], ["गाना रोक दिया।", "ठीक है, पॉज़ कर दिया।"]),
    (r"^Next track\.$", ["Okay, next one.", "Skipping this one."], ["अगला गाना लगा दिया।"]),
    (r"^Previous track\.$", ["Going back one.", "Okay, previous song."], ["पिछला गाना लगा दिया।"]),
    (r"^Playing (.+)\.$", ["Okay... playing \\1.", "Here's \\1, enjoy."], ["लीजिए, \\1 चला दिया।"]),
    (r"^Wi-Fi turned (on|off)\.$", ["Wi-Fi is \\1 now.", "Okay, Wi-Fi \\1."], ["वाई-फाई STATE कर दिया है।"]),
    (r"^Bluetooth turned (on|off)\.$", ["Bluetooth is \\1 now.", "Okay, Bluetooth \\1."], ["ब्लूटूथ STATE कर दिया है।"]),
    (r"^Dark mode (on|off)\.$", ["Dark mode \\1.", "Done, dark mode is \\1."], ["डार्क मोड STATE कर दिया है।"]),
    (r"^Screenshot saved to your desktop\.$",
     ["Got it, the screenshot's on your desktop.", "Screenshot taken, it's on your desktop."],
     ["स्क्रीनशॉट ले लिया, डेस्कटॉप पर सेव है।"]),
    (r"^Locking the screen\.$", ["Locking up now.", "Okay, locking the screen."], ["स्क्रीन लॉक कर रही हूँ।"]),
    (r"^Searching (YouTube|Google) for (.+)\.$",
     ["Okay, searching \\1 for \\2.", "Let me look up \\2 on \\1."], ["\\1 पर \\2 ढूंढ रही हूँ।"]),
    (r"^(?:.+ )?[Tt]imer set for (.+)\.$",
     ["Okay, \\1 timer, starting now.", "Sure, I'll let you know in \\1."], ["ठीक है, \\1 का टाइमर लगा दिया।"]),
    (r"^Brightness turned (up|down)\.$", ["Brightness \\1.", "Okay, turned the brightness \\1."],
     ["ब्राइटनेस STATE कर दी है।"]),
    (r"^Brightness set to (?:about )?(\d+) percent\.$", ["Brightness is at \\1 percent."], ["ब्राइटनेस \\1 प्रतिशत कर दी है।"]),
    (r"^Cancelled\.$", ["Okay, I won't.", "No problem, cancelled."], ["ठीक है, नहीं करती।", "कोई बात नहीं, रहने देते हैं।"]),
    (r"^I'll remind you to (.+) ((?:today|tomorrow|\w+day, \w+ \d+) at .+)\.$",
     ["Sure, I'll remind you to \\1 \\2.", "Got it, I'll remind you \\2 to \\1."],
     ["ठीक है, मैं आपको WHEN2 याद दिला दूँगी: \\1।", "हो गया, WHEN2 आपको याद दिला दूँगी, \\1।"]),
    (r"^Added a reminder: (.+)\.$", ["Okay, added a reminder to \\1.", "Done, reminder added: \\1."],
     ["रिमाइंडर लगा दिया: \\1।"]),
    (r"^Saved a note called (.+)\.$", ["Done, I saved a note called \\1.", "Okay, your note \\1 is saved."],
     ["\\1 नाम का नोट सेव कर दिया है।"]),
    (r"^Added (.+) to your calendar for (.+)\.$", ["Done, \\1 is on your calendar for \\2.", "Okay, I've added \\1 for \\2."],
     ["कैलेंडर में \\1 जोड़ दिया है, WHEN2।"]),
    (r"^I've opened (.+) for (.+) in your calendar app\. Just press Save\.$",
     ["Okay, \\1 for \\2 is ready in your calendar, just press Save.", "Done, I've opened \\1 for \\2, just hit Save."],
     ["कैलेंडर में \\1 खोल दिया है, WHEN2, बस सेव दबा दीजिए।"]),
    (r"^Created the folder (.+) in (.+)\.$", ["Done, I made a folder called \\1 in DIR2.", "Okay, new folder \\1 is in DIR2."],
     ["DIR2 में \\1 नाम का फ़ोल्डर बना दिया है।"]),
    (r"^Moved (.+) to (.+)\.$", ["Done, moved \\1 to DIR2.", "Okay, \\1 is now in DIR2."], ["\\1 को DIR2 में रख दिया है।"]),
    (r"^(.+) is in the Trash\.$", ["Okay, \\1 is in the Trash.", "Done, moved \\1 to the Trash."], ["\\1 ट्रैश में डाल दिया है।"]),
    (r"^Typed it\.$", ["Done, typed it.", "There you go."], ["टाइप कर दिया है।"]),
]
HI_DAYS = {"Monday": "सोमवार", "Tuesday": "मंगलवार", "Wednesday": "बुधवार", "Thursday": "गुरुवार", "Friday": "शुक्रवार",
           "Saturday": "शनिवार", "Sunday": "रविवार"}
HI_MONTHS = dict(zip(["January", "February", "March", "April", "May", "June", "July", "August", "September",
                      "October", "November", "December"],
                     ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर",
                      "नवंबर", "दिसंबर"]))


def hindi_when(phrase):
    """'today at 6 PM' -> 'आज शाम 6 बजे'; 'Wednesday, December 23 at 6:30 PM' -> 'बुधवार 23 दिसंबर को शाम साढ़े 6 बजे'."""
    m = re.match(r"(today|tomorrow|(\w+day), (\w+) (\d+)) at (\d{1,2})(?::(\d{2}))? ([AP]M)", phrase)
    if not m:
        return phrase
    day = {"today": "आज", "tomorrow": "कल"}.get(m.group(1)) or \
        f"{HI_DAYS.get(m.group(2), m.group(2))} {m.group(4)} {HI_MONTHS.get(m.group(3), m.group(3))} को"
    clock = hindi_time(int(m.group(5)), int(m.group(6) or 0), m.group(7))  # "अभी शाम के 6 बजे हैं।"
    clock = re.sub(r"^अभी |\s*(हुए|बजे) हैं।$", "", clock).replace(" के ", " ")
    return f"{day} {clock}" + ("" if "मिनट" in clock else " बजे")


def speak_dir(path):
    """'~/Documents/Taxes' -> 'Documents/Taxes' spoken as 'Taxes'; '~/Desktop' -> 'Desktop'."""
    return path.rstrip("/").split("/")[-1].replace("~", "your home folder") or path
STATE_HI = {"on": "चालू", "off": "बंद", "up": "ज़्यादा", "down": "कम"}
UNITS_HI = [(" minutes", " मिनट"), (" minute", " मिनट"), (" seconds", " सेकंड"), (" second", " सेकंड"),
            (" hours", " घंटे"), (" hour", " घंटे"), (" and ", " और ")]
COMPILED = [(re.compile(p), en, hi) for p, en, hi in RULES]


def hindi_time(h, m, ampm):
    h24 = h % 12 + (12 if ampm == "PM" else 0)
    part = ("रात" if h24 < 4 or h24 >= 20 else "सुबह" if h24 < 12 else "दोपहर" if h24 < 16 else "शाम")
    if m not in (0, 15, 30, 45):
        return f"अभी {part} के {h} बजकर {m} मिनट हुए हैं।"
    t = {0: f"{h}", 15: f"सवा {h}", 45: f"पौने {h % 12 + 1}",
         30: "डेढ़" if h == 1 else "ढाई" if h == 2 else f"साढ़े {h}"}[m]
    return f"अभी {part} के {t} बजे हैं।"


def english_time(h, m, ampm):
    when = f"{h} o'clock" if m == 0 else f"{h}:{m:02d}"
    if ampm == "AM" and h != 12:
        when += " in the morning"
    elif ampm == "PM" and 5 <= h <= 11:
        when += " in the evening"
    return random.choice([f"It's {when}.", f"It's {when} right now.", f"Right now it's {when}."])


def humanize(result, lang="en"):
    """Return a natural reply for a known tool result; unknown results are returned unchanged."""
    for rx, en, hi in COMPILED:
        m = rx.match(result.strip())
        if not m:
            continue
        if en == "TIME":
            h, mi, ap = int(m.group(1)), int(m.group(2)), m.group(3)
            return hindi_time(h, mi, ap) if lang == "hi" else english_time(h, mi, ap)
        out = m.expand(random.choice(hi if lang == "hi" else en))
        if "WHEN2" in out:
            out = out.replace("WHEN2", hindi_when(m.group(2)))
        if "DIR2" in out:
            out = out.replace("DIR2", speak_dir(m.group(2)))
        if lang == "hi":
            if "STATE" in out:
                out = out.replace("STATE", STATE_HI.get(m.group(1), m.group(1)))
            for a, b in UNITS_HI:
                out = out.replace(a, b)
        return out
    return result
