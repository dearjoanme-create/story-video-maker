"""內容類型：說故事、Podcast 對談、知識講解、冥想助眠。

每種類型有自己的 AI 提示（畫面描述、內容設定、首圖構想）、語音辨識提示，
以及建立新影片時的預設值（每張圖幾秒、是否剪「重來」、結尾漸暗、字幕是否燒進影片）。
每支影片的類型存在 settings.json 的 content 區塊：{"type": "podcast", "people": "none"}。
"""
from common import channel_settings

TYPES = {
    "story": {
        "label": "說故事／有聲書",
        "desc": "故事、小說、有聲書。插畫跟著情節走，角色和場景前後一致。",
        "kind": "一段說故事的旁白",
        "whisper": "以下是一段繁體中文的說故事旁白，請使用正確的標點符號。",
        "segment": "依「故事發生的地點／環境」分段（地點沒變就不要硬分）",
        "characters": "重複出現的重要角色（0–5 個）",
        "mood": "依情節表現情緒，可以有起伏，但不要血腥、恐怖或驚嚇的畫面",
        "palette_hint": "配合每一段的情境",
        "picture": "旁白講到的具體事物（人物、物件、動作、地點）要畫出來；旁白抽象時，用這一段環境中的象徵性畫面表現情緒",
        "thumb": "引起好奇、想知道故事接下來怎麼了",
        "defaults": {"target_sec": 15, "retake_cut": True, "fade_out": False, "burn": False, "people": "back"},
    },
    "podcast": {
        "label": "Podcast 對談",
        "desc": "一人或多人聊天、訪談。畫面用插畫表現正在聊的話題，不畫主持人。",
        "kind": "一集 Podcast 的對談內容",
        "whisper": "以下是一段繁體中文的 Podcast 對談，可能有兩個人以上在說話，請使用正確的標點符號。",
        "segment": "依「正在聊的話題」分段（話題沒變就不要硬分，通常 3–10 段）",
        "characters": "對談中反覆提到、需要畫出來的人物或角色（通常 0 個；主持人和來賓不用列）",
        "mood": "清楚、有主題感、適合當影片背景，不要太雜亂；可以生動，但不要嚇人",
        "palette_hint": "配合每個話題的氣氛",
        "picture": "用具體的畫面表現正在聊的主題（例如聊旅行就畫旅途的景色、聊理財就畫象徵性的物件與場景），"
                   "不要畫成兩個人在錄音室對話、也不要畫麥克風",
        "thumb": "點出這一集最吸引人的話題",
        "defaults": {"target_sec": 45, "retake_cut": False, "fade_out": False, "burn": True, "people": "none"},
    },
    "knowledge": {
        "label": "知識講解／讀書心得",
        "desc": "講解概念、分享一本書或一個主題。畫面用比喻和情境幫助理解。",
        "kind": "一段知識講解或讀書心得的旁白",
        "whisper": "以下是一段繁體中文的知識講解旁白，請使用正確的標點符號。",
        "segment": "依「講解的主題或章節」分段（主題沒變就不要硬分）",
        "characters": "講解中反覆出現、需要畫出來的人物（0–5 個，例如書裡的主角或舉例的人物）",
        "mood": "清楚、明亮、有條理，適合當講解影片的畫面；不要太雜亂",
        "palette_hint": "配合每個主題，整體一致",
        "picture": "用具體的情境或比喻畫出正在講的概念，讓觀眾一看就懂；旁白舉例時就畫那個例子",
        "thumb": "點出這支影片最想讓人知道的重點",
        "defaults": {"target_sec": 25, "retake_cut": True, "fade_out": False, "burn": True, "people": "normal"},
    },
    "sleep": {
        "label": "冥想／助眠",
        "desc": "睡前故事、冥想引導、放鬆音頻。畫面平靜柔和，影片結尾慢慢變暗。",
        "kind": "一段讓人放鬆入睡的旁白（睡前故事或冥想引導）",
        "whisper": "以下是一段繁體中文的睡前故事或冥想引導旁白，請使用正確的標點符號。",
        "segment": "依「發生的地點／環境」分段（地點沒變就不要硬分）",
        "characters": "重複出現的重要角色（0–5 個）",
        "mood": "平靜、柔和、明亮，適合助眠；不要描寫黑暗、恐怖、激烈動作",
        "palette_hint": "整體要明亮柔和、低對比；夜晚場景也要柔和可見，不要陰暗恐怖",
        "picture": "旁白講到的具體事物要畫出來；旁白抽象時，用這一段環境中寧靜的象徵性畫面表現",
        "thumb": "溫柔、讓人想放鬆聆聽，不聳動",
        "defaults": {"target_sec": 15, "retake_cut": True, "fade_out": True, "burn": False, "people": "back"},
    },
}

PEOPLE = {
    "back": ("人物只畫背影或遠景", "人物只能是背影或遠景，絕對不要描寫臉部。"),
    "normal": ("人物可以正面出現", "人物可以正面出現，但不要畫成寫實的真人肖像，也不要畫真實存在的名人。"),
    "none": ("畫面不出現人物", "畫面裡不要出現人物（可以有遠處很小的人影），用場景、物件和象徵表現內容。"),
}

DEFAULT_TYPE = "story"


def get(type_id=None):
    return TYPES.get(type_id or "", TYPES[DEFAULT_TYPE])


def current(channel=None):
    """目前影片的內容類型與人物規則：(類型 id, 類型資料, 人物規則 id)。舊影片沒有設定時當作「冥想／助眠」（原本的做法）。"""
    c = (channel or channel_settings()).get("content") or {}
    tid = c.get("type") if c.get("type") in TYPES else ("sleep" if not c else DEFAULT_TYPE)
    t = TYPES[tid]
    people = c.get("people") if c.get("people") in PEOPLE else t["defaults"]["people"]
    return tid, t, people


def people_rule(people):
    return PEOPLE.get(people, PEOPLE["back"])[1]


def public_list():
    """給介面用的清單。"""
    return [{"id": k, "label": v["label"], "desc": v["desc"], "defaults": v["defaults"]} for k, v in TYPES.items()]


def people_list():
    return [{"id": k, "label": v[0]} for k, v in PEOPLE.items()]
