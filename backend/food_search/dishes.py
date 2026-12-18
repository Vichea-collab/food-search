"""Dish recognition (photo -> which dish) and recipes (how to make it, how long it takes).

A food photo can be classified into a Food-101 or Khmer dish, with
  * the EfficientNet-B0 trained in food_classification.ipynb (models/food101_efficientnet_b0.pt), or, while that
    file is missing, CLIP zero-shot (the photo is compared with sentences like "a photo of pizza, a type of food.").
Dish -> its recipe from data/recipes.csv (Food.com: ingredients, steps, prep / cook minutes; built by
scripts/dishes/recipes_foodcom.py).
Message -> is it a recipe question ("how do I make it?", "how many minutes?"), and about which dish?

  init()                                   called by search.init(): dish list, recipes, model
  available() / model_label()              can photos be recognised, and by which model
  classify(path, k=3)                      [{"id", "name", "confidence"}, ...], best first (the model only)
  recognise(path, k=3)                     top guesses or a non-food category
  dish_json(id, ...) / recipe_json(id)     what the API returns
  find_dish(text)                          a dish named in a message, or None
  recipe_intent(text, has_dish)            None, or what the question asks: time | ingredients | servings |
                                           calories | steps | other
  recipe_answer(question, id, lang, ...)   {text, provider, model, label, focus}
"""
import json
import logging
import re

import pandas as pd
import torch

from .config import DATA_DIR, ROOT
from .llm import NoModelAnswered, as_sentences, complete

log = logging.getLogger("food_search.dishes")

MODELS_DIR = ROOT / "models"
MODEL_PATH = MODELS_DIR / "food101_efficientnet_b0.pt"
CLASSES_PATH = MODELS_DIR / "food101_classes.json"
RECIPES_PATH = DATA_DIR / "recipes.csv"
KNOWLEDGE_PATH = DATA_DIR / "dish_knowledge.csv"   # what each dish is (Wikipedia or our own text), EN + KH
SURE_AT = 0.59            # below this: "it might be ..." + other guesses. From validation: right 90% of the time above it
LOW_AT = 0.35             # below this it does not act on the guess: "I can't tell", the other guesses and a photo tip. Measured 16 Nov
                          # on 4,377 test photos: right 43% at 25-30%, 53% at 30-35%, 65% at 35-50%, 81% at 50-70%, 97% above 70%
CLIP_TEMPLATES = ["a photo of {}, a type of food.", "a close-up photo of {}.", "a photo of a plate of {}.",
                  "{}, food photography."]      # the same sentences as food_classification.ipynb, section 5

DISHES = {}               # id -> display name ("pad_thai" -> "Pad thai")
DISH_INFO = {}            # id -> {"name_kh": "ឡុកឡាក់", "search": "lok lak"} (Khmer dishes)
RECIPES = {}              # id -> recipe dict
KNOWLEDGE = {}            # id -> {about_en, about_kh, about_kh_by, source, source_url} (scripts/dishes/dish_knowledge.py)
_model = {}               # kind, label, model, transform, classes, text (CLIP)
_name_re = None           # every dish name and alias, longest first
_name_ids = {}            # lower-case name -> dish id

# Other names people use for a dish (the display names are matched too)
ALIASES = {"hamburger": ["burger", "burgers", "cheeseburger"], "donuts": ["doughnut", "doughnuts", "donut"],
           "cup_cakes": ["cupcake", "cupcakes"], "french_fries": ["fries"], "hot_dog": ["hot dogs", "hotdog"],
           "macaroni_and_cheese": ["mac and cheese", "mac n cheese", "mac & cheese"], "tacos": ["taco"],
           "dumplings": ["dumpling", "dim sum", "siu mai", "shumai"], "gyoza": ["potstickers", "pot stickers"],
           "spring_rolls": ["spring roll"], "chicken_wings": ["wings", "buffalo wings"], "waffles": ["waffle"],
           "pancakes": ["pancake"], "churros": ["churro"], "macarons": ["macaron"], "samosa": ["samosas"],
           "beignets": ["beignet"], "escargots": ["escargot", "snails"], "omelette": ["omelet"],
           "spaghetti_bolognese": ["bolognese"], "spaghetti_carbonara": ["carbonara"], "pho": ["phở"],
           "creme_brulee": ["creme brulee", "crème brûlée"], "ice_cream": ["icecream"], "lasagna": ["lasagne"],
           "steak": ["beef steak"], "pork_chop": ["pork chops"], "oysters": ["oyster"], "scallops": ["scallop"],
           "mussels": ["mussel"], "deviled_eggs": ["devilled eggs"], "crab_cakes": ["crab cake"],
           "onion_rings": ["onion ring"], "lobster_roll_sandwich": ["lobster roll"], "cheese_plate": ["cheese board"],
           "pulled_pork_sandwich": ["pulled pork"], "grilled_cheese_sandwich": ["grilled cheese"],
           "chicken_quesadilla": ["quesadilla", "quesadillas"], "breakfast_burrito": ["burrito"],
           "kh_amok": ["អាម៉ុក", "amok trey"], "kh_lok_lak": ["loklak", "beef lok lak"], "kh_kuy_teav": ["kuyteav", "kuy tieu"],
           "kh_bai_sach_chrouk": ["bay sach chrouk", "pork rice"], "kh_num_banh_chok": ["nom banh chok", "khmer noodles"],
           "kh_prahok_ktiss": ["prahok ktis", "prahok khtis", "prahok ktiss", "ប្រហុកខ្ទិះ"],
           "kh_samlor_machu_kroeung": ["machu kroeung", "samlor machu kreung", "ម្ជូរគ្រឿង"],
           "kh_samlor_machu_ktis": ["machu ktis", "samlar machu ktis", "ម្ជូរខ្ទិះ"],
           "kh_sngor_chruok_moan": ["sngor chruok", "sngao chruok moan", "ស្ងោរជ្រក់"],
           "kh_teuk_kroeung": ["teuk kreung", "tuk kroeung", "tuk kreung"],
           "kh_cha_kdam_kampot": ["cha kdam", "cha kdam kchey", "kampot pepper crab", "pepper crab"],
           "kh_cha_trop_dot": ["cha trop", "trop dot", "eggplant pork", "ត្រប់ដុត"],
           "kh_cha_kroeung_ko": ["cha kroeung", "cha kreung", "lemongrass beef", "ឆាគ្រឿង"],
           "kh_prahok_ang": ["prahok ang", "grilled prahok", "ប្រហុកអាំង"],
           "kh_bok_lahong": ["papaya salad", "som tam", "green papaya salad", "som tum"],
           "kh_nhoam_svay": ["nhoam svay", "nham svay", "mango salad", "green mango salad", "ញាំស្វាយ"],
           "kh_lort_cha": ["lort cha", "lot cha", "silver needle noodles", "pin noodles"],
           "kh_mee_kola": ["mi kola", "kola noodles", "battambang noodles"],
           "kh_num_pang_pate": ["num pang", "numpange", "khmer sandwich", "cambodian baguette", "នំប៉័ង"],
           "kh_bai_moan_siemreap": ["bai moan", "bay moan", "chicken rice", "siem reap chicken rice", "បាយមាន់"],
           "kh_num_banh_chok_kampot": ["num banh chok kampot", "nom banh chok kampot", "នំបញ្ចុកកំពត"],
           "kh_sach_ko_ang_jakak": ["sach ko ang", "beef skewers", "beef skewer", "សាច់គោអាំង"],
           "kh_sankhya_lapov": ["sangkhya lapov", "pumpkin custard", "sangkhya", "sankhya"],
           "kh_num_kom": ["nom kom", "sticky rice cake"],
           "kh_num_ansorm_chek": ["ansorm chek", "num ansom chek", "ansom chek", "អន្សមចេក"],
           "kh_num_plae_ai": ["nom plae ai", "plae ai", "ផ្លែអាយ"],
           "kh_cha_houy_teuk": ["cha houy teuk", "cha houy", "ចាហួយ"],
           "kh_banh_ja_neuk": ["banh chaneuk", "banh ja neuk", "ginger dumplings"],
           "kh_khor_trey": ["khor trei", "braised fish", "caramel fish", "ខត្រី"],
           "kh_cha_spey_kdov": ["cha trakuon", "cha trakuon preng khyâng", "morning glory", "water spinach", "ឆាត្រកួន"],
           "kh_kuy_teav_kok": ["kuyteav kok", "dry noodles", "dry kuy teav"],
           "kh_cha_mi_hoon": ["cha mi hoon", "cha mee hoon", "glass noodles"],
           "kh_sngor_chruok_spey": ["sngor chruok spey", "mustard greens soup"],
           "kh_tuk_trey_koh_kong": ["koh kong sauce", "tuk trey koh kong", "teuk trey koh kong"],
           "kh_cha_preng_khtis": ["cha preng ktis", "seafood kroeung"],
           "kh_samlor_mju_prey": ["samlor mju prey", "samlor machu prey"],
           "kh_bok_trop_kchey": ["bok trop", "pea eggplant"],
           "kh_nhoam_trey_sdath": ["pomelo salad", "nhoam kroch thlong", "ញាំក្រូចថ្លុង"],
           "kh_borbor_tnaot": ["borbor tnaot", "palm pudding", "palm fruit dessert"],
           "kh_cha_kdam_kroeung": ["crab kroeung", "cha kdam kreung"],
           "kh_sngor_trey_bampe": ["sngor trey", "fish tamarind soup", "sngor trey sleuk ampil"]}


# the Khmer names people write for common international dishes ("តើ ផាត់ថៃ ប្រើពេលប៉ុន្មាននាទី?"), added to ALIASES
KHMER_ALIASES = {"pad_thai": ["ផាត់ថៃ", "ផាតថៃ"], "pizza": ["ភីហ្សា"], "sushi": ["ស៊ូស៊ី"], "ramen": ["រ៉ាមេន", "មីរ៉ាមេន"],
                 "ice_cream": ["ការ៉េម"], "french_fries": ["ដំឡូងបារាំងបំពង", "ដំឡូងបំពង"], "fried_rice": ["បាយឆា"],
                 "pho": ["ហ្វឺ"], "steak": ["ស្តេក", "ស្ទេក"], "chicken_wings": ["ស្លាបមាន់", "ស្លាបមាន់បំពង"],
                 "spring_rolls": ["ចាយយ៉", "ណែម"], "dumplings": ["នំប៉ាវ", "ខូវចី"], "donuts": ["ដូណាត់", "នំកង់"],
                 "waffles": ["វ៉ាហ្វល"], "spaghetti_bolognese": ["ស្ប៉ាហ្គេទី", "ស្ពាហ្គេទី"], "hot_dog": ["ហតដក"],
                 "fried_calamari": ["មឹកបំពង"], "grilled_salmon": ["ត្រីសាលម៉ុនអាំង"], "omelette": ["ពងមាន់ចៀន", "ពងទាចៀន"],
                 "hamburger": ["ប៊ឺហ្គឺ", "បឺហ្គឺ", "ហាំប៊ឺហ្គឺ"]}
for _dish, _names in KHMER_ALIASES.items():
    ALIASES.setdefault(_dish, []).extend(_names)


GENERIC_NAMES = {"beef salad", "sour soup", "vegetable soup"}   # too general to name one dish

# ======================= loading =======================

def init():
    """Loads the dish list, the recipes and the photo model. Safe to call again; never raises."""
    global _name_re, _name_ids
    try:
        dish_list = json.loads(CLASSES_PATH.read_text(encoding="utf-8"))
        DISHES.clear()
        DISHES.update({d["id"]: d["name"] for d in dish_list})
        DISH_INFO.clear()
        DISH_INFO.update({d["id"]: d for d in dish_list})
    except (OSError, ValueError) as e:
        log.warning("no dish list (%s): photo recognition and recipes are off", e)
        return
    RECIPES.clear()
    if RECIPES_PATH.exists():
        for r in pd.read_csv(RECIPES_PATH, dtype={"recipe_id": str}).to_dict("records"):
            r["ingredients"], r["steps"] = json.loads(r["ingredients"]), json.loads(r["steps"])
            r = {k: (None if isinstance(v, float) and pd.isna(v) else v) for k, v in r.items()}
            for k in ("prep_minutes", "cook_minutes", "total_minutes", "servings", "calories_per_serving"):
                r[k] = int(r[k]) if r[k] is not None else None       # read as float when a column has gaps
            RECIPES[r["dish_id"]] = r
    KNOWLEDGE.clear()
    if KNOWLEDGE_PATH.exists():
        KNOWLEDGE.update({r["dish_id"]: r for r in pd.read_csv(KNOWLEDGE_PATH, dtype=str).fillna("").to_dict("records")})
    for dish_id, r in RECIPES.items():          # dishes with a recipe but no photo class (amok, kuy teav, ...)
        if dish_id not in DISHES:
            DISHES[dish_id] = r["dish_name"]
            DISH_INFO[dish_id] = {"id": dish_id, "name": r["dish_name"], "name_kh": r.get("dish_name_kh") or "",
                                  "search": r.get("search") or ""}
    names = {}
    for dish_id, name in DISHES.items():
        info = DISH_INFO.get(dish_id, {})
        short = re.sub(r"\s*\(.*\)$", "", name)                 # "Lok lak", "Khor (caramelised…)" -> "Khor"
        inside = re.findall(r"\(([^)]*)\)", name)                 # "Beef stew (sach ko kho)" -> "sach ko kho"
        for n in [name, short, dish_id.removeprefix("kh_").replace("_", " "), info.get("name_kh", "")] + inside \
                + ALIASES.get(dish_id, []):
            if n and len(n) > 2 and n.lower() not in GENERIC_NAMES:
                names[n.lower()] = dish_id
    # longest first, so "chicken wings" wins over "wings" and "french onion soup" over "french fries"' "fries".
    # Latin names need word boundaries; Khmer script has no spaces between words, so Khmer names match anywhere.
    alts = [re.escape(n) if not n.isascii() else rf"\b{re.escape(n)}\b" for n in sorted(names, key=len, reverse=True)]
    _name_re = re.compile("(" + "|".join(alts) + ")", re.I)
    _name_ids = names
    _load_model()
    log.info("dishes ready: %d dishes, %d recipes, photo model: %s", len(DISHES), len(RECIPES), model_label() or "none")


def _load_model():
    _model.clear()
    try:
        if MODEL_PATH.exists():
            import torchvision
            from torchvision import transforms as T
            from .search import DEVICE
            ckpt = torch.load(MODEL_PATH, map_location="cpu", weights_only=True)
            net = torchvision.models.efficientnet_b0(weights=None)
            net.classifier[1] = torch.nn.Linear(net.classifier[1].in_features, len(ckpt["classes"]))
            net.load_state_dict(ckpt["state_dict"])
            _model.update(kind="efficientnet", model=net.eval().to(DEVICE), classes=list(ckpt["classes"]),
                          transform=T.Compose([T.Resize(ckpt["resize"]), T.CenterCrop(ckpt["img_size"]), T.ToTensor(),
                                               T.Normalize(ckpt["mean"], ckpt["std"])]),
                          label="EfficientNet-B0 (Food-101" + (" + Khmer dishes" if any(c.startswith("kh_") for c in ckpt["classes"]) else "")
                                + ")" + (" · quick run" if ckpt.get("quick_run") else ""),
                          top1=ckpt.get("test_top1"), temperature=float(ckpt.get("temperature") or 1.0),
                          evaluation={key: ckpt.get(key) for key in ("test_top1_food101", "test_top1_khmer",
                                      "test_top5_khmer", "food101_test_sample", "trained")})
        else:
            from .search import DEVICE, load_clip
            model, preprocess, tokenizer = load_clip()
            classes = list(DISHES)
            with torch.no_grad():
                vectors = []
                for dish_id in classes:
                    tokens = tokenizer([t.format(clip_name(dish_id)) for t in CLIP_TEMPLATES]).to(DEVICE)
                    v = model.encode_text(tokens).float()
                    v = (v / v.norm(dim=-1, keepdim=True)).mean(dim=0)
                    vectors.append(v / v.norm())
            _model.update(kind="clip", model=model, transform=preprocess, classes=classes, text=torch.stack(vectors),
                          label="CLIP zero-shot")
    except Exception as e:                       # no weights, no CLIP download offline, ...
        log.warning("photo model not loaded (%s)", e)
        _model.clear()


def clip_name(dish_id) -> str:
    """What CLIP reads for a dish (as in food_classification.ipynb): Khmer dishes are described as Cambodian."""
    name = DISHES[dish_id].lower()
    return f"cambodian {name}" if dish_id.startswith("kh_") else name


def search_words(dish_id) -> str:
    """What the place search looks for: 'lok lak', not 'Lok lak'; 'khmer curry kari', not 'Khmer curry (kari)'."""
    return DISH_INFO.get(dish_id, {}).get("search") or DISHES.get(dish_id, dish_id.replace("_", " "))


def dish_name(dish_id, lang="en") -> str:
    info = DISH_INFO.get(dish_id, {})
    if lang == "kh" and info.get("name_kh"):
        return f"{info['name_kh']} ({DISHES[dish_id]})"
    return DISHES.get(dish_id, dish_id.replace("_", " ").capitalize())


def input_preview(img):
    """What the model actually sees: the photo resized and centre-cropped (the first two steps of its transform,
    before the colours are normalised). For the demo page."""
    steps = getattr(_model.get("transform"), "transforms", [])
    for step in steps[:2]:
        img = step(img)
    return img


def checkpoint_evaluation():
    return _model.get("evaluation")


def class_count() -> int:
    return len(_model.get("classes") or [])


def input_size():
    steps = getattr(_model.get("transform"), "transforms", [])
    size = getattr(steps[1], "size", None) if len(steps) > 1 else None
    return int(size[0] if isinstance(size, (tuple, list)) else size) if size else None


def available() -> bool:
    return bool(_model) and bool(DISHES)


def model_label():
    return _model.get("label")


# ======================= photo -> dish =======================

@torch.no_grad()
def _run_model(img):
    """Return the class probabilities for a PIL photo."""
    from .search import DEVICE
    x = _model["transform"](img).unsqueeze(0).to(DEVICE)
    if _model["kind"] == "clip":
        v = _model["model"].encode_image(x).float()
        v = v / v.norm(dim=-1, keepdim=True)
        logits = 100 * v @ _model["text"].T
    else:
        logits = _model["model"](x).float() / _model.get("temperature", 1.0)
    return logits.softmax(dim=1)[0].cpu()


def _top(probs, k):
    p, idx = probs.topk(min(k, len(probs)))
    classes = _model["classes"]
    return [{"id": classes[i], "name": DISHES.get(classes[i], classes[i].replace("_", " ").capitalize()),
             "confidence": round(float(q), 3)} for q, i in zip(p.tolist(), idx.tolist())]


# ======================= photo screening =======================
# OpenCLIP screens the photo before the dish model ranks its supported classes.
NOT_FOOD_AT = 0.40
NOT_FOOD_GROUPS = {
    "food": ["a photo of food", "a plate of cooked food", "a dish served in a restaurant", "a bowl of soup or noodles",
             "a dessert or cake", "street food", "a close-up photo of a meal",
             "a market stall selling food", "ingredients and fruit"],
    "drink": ["a photo of a beverage in a cup or glass", "a cup of coffee or a latte",
              "a glass of iced tea or bubble tea", "a glass of juice or a smoothie",
              "a bottle or can of a beverage"],
    "person": ["a photo of a person", "a selfie of a person's face", "a portrait of a man", "a portrait of a woman",
               "a group of people", "a photo of a child"],
    "animal": ["a photo of an animal", "a photo of a dog", "a photo of a cat", "a photo of a bird"],
    "place": ["a photo of a building", "a street scene", "a landscape", "a room interior", "a photo of a car",
              "a temple"],
    "text": ["a screenshot", "a document with text", "a logo or poster", "a drawing or cartoon", "a map"],
}
_gate = {}


@torch.no_grad()
def not_food(img):
    """Return the reason for skipping dish classification, or None if the photo passes.

    If OpenCLIP is unavailable, let the dish model handle the photo.
    """
    try:
        from .search import DEVICE, load_clip
        model, preprocess, tokenizer = load_clip()
        if not _gate:
            vectors, owner = [], []
            for i, prompts in enumerate(NOT_FOOD_GROUPS.values()):
                v = model.encode_text(tokenizer(prompts).to(DEVICE)).float()
                vectors.append(v / v.norm(dim=-1, keepdim=True))
                owner += [i] * len(prompts)
            _gate.update(text=torch.cat(vectors), owner=torch.tensor(owner))
        v = model.encode_image(preprocess(img).unsqueeze(0).to(DEVICE)).float()
        v = v / v.norm(dim=-1, keepdim=True)
        p = (100 * v @ _gate["text"].T).softmax(1)[0].cpu()
        scores = {group: float(p[_gate["owner"] == i].sum()) for i, group in enumerate(NOT_FOOD_GROUPS)}
    except Exception as e:
        log.warning("food check skipped (%s)", e)
        return None
    strongest = max(scores, key=scores.__getitem__)
    if strongest == "drink":
        return "drink"
    if scores["food"] >= NOT_FOOD_AT:
        return None
    return max((group for group in scores if group != "food"), key=scores.__getitem__)


def classify(path, k=3) -> list:
    """The k most likely dishes for a photo (the model alone), best first. Raises if the file is not an image."""
    from PIL import Image
    with Image.open(path) as img:
        return _top(_run_model(img.convert("RGB")), k)


def recognise(path, k=3) -> dict:
    """Reject non-food images or return the model's top dish guesses."""
    from PIL import Image
    with Image.open(path) as source:
        img = source.convert("RGB")
    rejected = not_food(img)
    return {"guesses": [] if rejected else _top(_run_model(img), k), "not_food": rejected}


# ======================= texts =======================

TEXT = {
    "en": {
           "not_food_drink": "This looks like a drink. Photo classification supports dishes only. "
                             "Please send a photo of a dish.",
           "not_food_person": "That looks like a person, not a dish. Send me a photo of food and I'll tell you what "
                              "it is, or ask me where to eat something.",
           "not_food_animal": "That looks like an animal, not a dish. Send me a photo of food and I'll tell you what "
                              "it is, or ask me where to eat something.",
           "not_food_place": "That looks like a place or a scene, not a dish. Send me a photo of food and I'll tell "
                             "you what it is, or ask me where to eat nearby.",
           "not_food_text": "That looks like a screenshot or a drawing, not a photo of food. Send me a photo of a dish "
                            "and I'll tell you what it is, or ask me where to eat something.",
           "sure": "This looks like **{dish}** ({p}% sure).",
           "unsure": "I'm not sure. My best guess is **{dish}** ({p}%).",
           "unsure_low": "I can't tell what this is. My best guess is **{dish}**, but I'm only {p}% sure. "
                         "A closer, clearer photo in good light helps.",
           "picked": "**{dish}**",
           "about_yes": "Yes, I know **{dish}**!", "about_name": "**{dish}**",
           "about_source": "Source: [Wikipedia]({url})",
           "about_source_tr": "Source: [Wikipedia]({url})",
           "about_more": "I have its recipe and can find places in Cambodia that serve it.",
           "about_places": "I can find places in Cambodia that serve it.",
           "no_recipe": "I don't have a recipe for {dish} yet.",
           "time": "**{title}** takes about **{total}** in total: {prep} to prepare and {cook} to cook.",
           "time_no_cook": "**{title}** takes about **{total}** to prepare (no cooking).",
           "wait": " The recipe also has waiting time ({what}), which these times may not include.",
           "serves": " It serves {n}.",
           "ingredients": "**{title}** needs {n} ingredients:",
           "steps": "How to make **{title}**: {n} steps, about {total} in total.",
           "servings": "**{title}** serves {n}.",
           "servings_unknown": "The recipe for {title} does not say how many it serves.",
           "time_unknown": "I don't have cooking times for **{title}** (the source only lists its ingredients).",
           "steps_none": "I don't have step-by-step instructions for **{title}** yet (the source only lists its "
                         "ingredients). **{title}** needs {n} ingredients:",
           "calories": "**{title}** has about **{cal} calories** per serving.",
           "calories_unknown": "The recipe for {title} has no calorie information.",
           "other": "Here is the recipe for **{title}**.",
           "min": "{n} min", "h": "{h} h", "hmin": "{h} h {m} min",
           "chill": "chilling", "marinate": "marinating", "rise": "letting the dough rise", "freeze": "freezing",
           "rest": "resting", "soak": "soaking"},
    "kh": {
           "not_food_drink": "រូបនេះមើលទៅដូចជាភេសជ្ជៈ។ មុខងារសម្គាល់តាមរូបថតស្គាល់តែមុខម្ហូបប៉ុណ្ណោះ។ "
                             "សូមផ្ញើរូបថតមុខម្ហូប។",
           "not_food_person": "នេះមើលទៅដូចជាមនុស្ស មិនមែនម្ហូបទេ។ សូមផ្ញើរូបថតម្ហូបមក ខ្ញុំនឹងប្រាប់ថាជាអ្វី "
                              "ឬសួរខ្ញុំថាត្រូវញ៉ាំនៅឯណា។",
           "not_food_animal": "នេះមើលទៅដូចជាសត្វ មិនមែនម្ហូបទេ។ សូមផ្ញើរូបថតម្ហូបមក ខ្ញុំនឹងប្រាប់ថាជាអ្វី "
                              "ឬសួរខ្ញុំថាត្រូវញ៉ាំនៅឯណា។",
           "not_food_place": "នេះមើលទៅដូចជាកន្លែង ឬទេសភាព មិនមែនម្ហូបទេ។ សូមផ្ញើរូបថតម្ហូបមក ខ្ញុំនឹងប្រាប់ថាជាអ្វី "
                             "ឬសួរខ្ញុំថាត្រូវញ៉ាំនៅជិតៗឯណា។",
           "not_food_text": "នេះមើលទៅដូចជារូបថតអេក្រង់ ឬគំនូរ មិនមែនរូបថតម្ហូបទេ។ សូមផ្ញើរូបថតម្ហូបមក ខ្ញុំនឹងប្រាប់ថាជាអ្វី "
                            "ឬសួរខ្ញុំថាត្រូវញ៉ាំនៅឯណា។",
           "sure": "នេះមើលទៅដូចជា **{dish}** (ប្រាកដ {p}%)។",
           "unsure": "ខ្ញុំមិនប្រាកដទេ។ ការស្មានល្អបំផុតរបស់ខ្ញុំគឺ **{dish}** ({p}%)។",
           "unsure_low": "ខ្ញុំមិនអាចកំណត់ថានេះជាអ្វីទេ ការស្មានល្អបំផុតរបស់ខ្ញុំគឺ **{dish}** ប៉ុន្តែប្រាកដត្រឹមតែ {p}% ប៉ុណ្ណោះ។ "
                         "រូបថតជិតៗ ច្បាស់ និងមានពន្លឺល្អនឹងជួយបាន។",
           "picked": "**{dish}**",
           "about_yes": "បាទ ខ្ញុំស្គាល់ **{dish}**!", "about_name": "**{dish}**",
           "about_source": "ប្រភព៖ [Wikipedia]({url})",
           "about_source_tr": "ប្រភព៖ [Wikipedia]({url}) (បកប្រែដោយ AI)",
           "about_more": "ខ្ញុំមានរូបមន្តរបស់វា ហើយអាចរកកន្លែងនៅកម្ពុជាដែលលក់វាបាន។",
           "about_places": "ខ្ញុំអាចរកកន្លែងនៅកម្ពុជាដែលលក់វាបាន។",
           "no_recipe": "ខ្ញុំមិនទាន់មានរូបមន្តសម្រាប់ {dish} នៅឡើយទេ។",
           "time": "**{title}** ប្រើពេលប្រហែល **{total}** សរុប៖ រៀបចំ {prep} និងចម្អិន {cook}។",
           "time_no_cook": "**{title}** ប្រើពេលរៀបចំប្រហែល **{total}** (មិនចាំបាច់ចម្អិន)។",
           "wait": " រូបមន្តនេះក៏មានពេលរង់ចាំ ({what}) ដែលពេលខាងលើប្រហែលមិនបានរាប់បញ្ចូល។",
           "serves": " សម្រាប់ {n} នាក់។",
           "ingredients": "**{title}** ត្រូវការគ្រឿងផ្សំ {n} មុខ៖",
           "steps": "របៀបធ្វើ **{title}**៖ {n} ជំហាន ប្រហែល {total} សរុប។",
           "servings": "**{title}** សម្រាប់ {n} នាក់។",
           "servings_unknown": "រូបមន្ត {title} មិនបានប្រាប់ថាសម្រាប់ប៉ុន្មាននាក់ទេ។",
           "time_unknown": "ខ្ញុំមិនមានពេលវេលាចម្អិនសម្រាប់ **{title}** ទេ (ប្រភពមានតែគ្រឿងផ្សំប៉ុណ្ណោះ)។",
           "steps_none": "ខ្ញុំមិនទាន់មានជំហានធ្វើសម្រាប់ **{title}** ទេ (ប្រភពមានតែគ្រឿងផ្សំប៉ុណ្ណោះ)។ "
                         "**{title}** ត្រូវការគ្រឿងផ្សំ {n} មុខ៖",
           "calories": "**{title}** មានប្រហែល **{cal} កាឡូរី** ក្នុងមួយចំណែក។",
           "calories_unknown": "រូបមន្ត {title} មិនមានព័ត៌មានកាឡូរីទេ។",
           "other": "នេះជារូបមន្តសម្រាប់ **{title}**។",
           "min": "{n} នាទី", "h": "{h} ម៉ោង", "hmin": "{h} ម៉ោង {m} នាទី",
           "chill": "ដាក់ទូទឹកកក", "marinate": "ប្រឡាក់", "rise": "ទុកម្សៅឱ្យដុះ", "freeze": "ដាក់ក្លាសេ",
           "rest": "ទុកឱ្យសម្រាក", "soak": "ត្រាំ"},
}
TEXT["km"] = TEXT["kh"]
# waiting a recipe's prep/cook minutes may leave out ("chill" must not match "chilli")
WAIT_WORDS = {"chill": r"\b(chill(ed|ing)?\b|refrigerat|fridge|overnight)", "marinate": r"\bmarinat",
              "rise": r"\b(rise|double in size|proof)",
              "freeze": r"\bfreez", "soak": r"\bsoak", "rest": r"\b(let (it )?rest|rest for)"}


def fmt_minutes(n, lang="en") -> str:
    t = TEXT[lang]
    n = int(n or 0)
    if n < 60:
        return t["min"].format(n=n)
    return t["h"].format(h=n // 60) if n % 60 == 0 else t["hmin"].format(h=n // 60, m=n % 60)


def waiting(recipe) -> list:
    text = " ".join(recipe["steps"]).lower()
    return [k for k, rx in WAIT_WORDS.items() if re.search(rx, text)]


def not_food_text(kind, lang="en") -> str:
    """The reply to a photo that is not food (kind: see not_food)."""
    return TEXT.get(lang, TEXT["en"])["not_food_" + kind]


def photo_lead(dish, lang="en") -> str:
    """The sentence above the dish: '... looks like Pizza (93% sure).' (no confidence = a dish named in chat)."""
    t = TEXT.get(lang, TEXT["en"])
    name = dish_name(dish["id"], lang)
    if dish.get("confidence") is None:
        return t["picked"].format(dish=name)
    key = "sure" if dish["confidence"] >= SURE_AT else "unsure" if dish["confidence"] >= LOW_AT else "unsure_low"
    return t[key].format(dish=name, p=min(99, round(dish["confidence"] * 100)))   # a model is never 100% right


def dish_json(dish_id, confidence=None, alternatives=None) -> dict:
    return {"id": dish_id, "name": DISHES.get(dish_id, dish_id.replace("_", " ").capitalize()),
            "name_kh": DISH_INFO.get(dish_id, {}).get("name_kh") or None, "khmer": dish_id.startswith("kh_"),
            "confidence": confidence, "sure": confidence is None or confidence >= SURE_AT,
            "low": confidence is not None and confidence < LOW_AT,
            "alternatives": alternatives or [], "model": model_label() if confidence is not None else None,
            "has_recipe": dish_id in RECIPES}


def recipe_json(dish_id):
    r = RECIPES.get(dish_id)
    if not r:
        return None
    return {"dish_id": dish_id, "dish_name": r["dish_name"], "title": r["recipe_title"],
            "description": r.get("description") or None, "prep_minutes": r["prep_minutes"],
            "cook_minutes": r["cook_minutes"], "total_minutes": r["total_minutes"], "servings": r.get("servings"),
            "calories": r.get("calories_per_serving"), "difficulty": r.get("difficulty"),
            "ingredients": r["ingredients"], "steps": r["steps"], "waiting": waiting(r),
            "source": r.get("source") or "Food.com", "source_url": r.get("source_url") or None}


# ======================= message -> recipe question =======================

STEPS_RE = re.compile(r"\b(recipes?|how (do|can|should|would|to) (i |you |we |one )?(make|cook|prepare|bake|do)|"
                      r"how (is|are) (it|this|that|they) (made|cooked|prepared)|steps?|method|instructions?|"
                      r"teach me|show me how)\b|រូបមន្ត|របៀបធ្វើ|របៀបចម្អិន|"
                      r"(ធ្វើ(?!ដំណើរ|ការ)|ចម្អិន|ស្ល|ឆា|អាំង|ចៀន).{0,12}?(ម៉េច|ម្តេច|ម្ដេច)", re.I)   # "ធ្វើម្ហូបនេះយ៉ាងម៉េច?"
TIME_RE = re.compile(r"\b(how long|how many (minutes|mins|hours)|how much time|(cook|cooking|prep|preparation|baking|"
                     r"total) time|takes? to (make|cook|prepare|bake)|(minutes|hours) to (make|cook|prepare|bake))\b|"
                     r"ប៉ុន្មាននាទី|ប៉ុន្មានម៉ោង|យូរប៉ុណ្ណា|យូរទេ|ប្រើពេល", re.I)
INGREDIENTS_RE = re.compile(r"\b(ingredients?|what (do|will) (i|you|we) need|what('s| is) in (it|this|that|them)|"
                            r"what goes in|shopping list|made (of|from|with))\b|គ្រឿងផ្សំ|(ត្រូវការ|ដាក់|ប្រើ|គ្រឿង).{0,10}?អ្វីខ្លះ", re.I)
SERVINGS_RE = re.compile(r"\b(servings?|serves|how many (people|persons|portions|plates))\b|ប៉ុន្មាននាក់", re.I)
CALORIES_RE = re.compile(r"\b(calories?|kcal|nutrition|healthy)\b|កាឡូរី", re.I)
# a free question about the dish just shown ("can I use chicken instead?"): answered by the AI from the recipe
OTHER_RE = re.compile(r"\b(instead|substitut\w*|replace|without|swap|vegetarian|vegan|spicy|oven|air ?fryer|grill|"
                      r"fry|bake|store|keep|freeze|reheat|leftovers?|ahead|kids|easy|hard|difficult|serve with|"
                      r"pair|side dish|origin)\b", re.I)
# about the dish itself, not its recipe: answered from its description (data/dish_knowledge.csv) and recipe
KNOW_RE = re.compile(r"\b(tastes?|tasted|tasting|flavou?rs?|sweet|sour|salty|bitter|healthy|history|historical|"
                     r"origins?|originat\w*|mean|means|meaning|national dish|traditional|famous|popular|well known|"
                     r"eaten (for|with|at|in)|eat it with|when do (people|cambodians|khmer people|you) eat|"
                     r"difference between|different from|similar to|halal|kind of (food|dish)|type of (food|dish))\b|"
                     r"ប្រវត្តិ|រសជាតិ|ហឹរ|ផ្អែម|ជូរ|ប្រៃ|ល្អសម្រាប់សុខភាព|មានន័យ|ល្បី", re.I)
# "where does amok come from?" has "where" but is no place question
ORIGIN_RE = re.compile(r"\bwhere\b.*\b(come|comes|came)\s+from\b|\boriginat\w*|មកពីណា|កើតចេញពី|មកពីប្រទេសណា", re.I)
ASKS_ME_RE = re.compile(r"\b(can|could|should|do|may) (i|we|you)\b", re.I)    # "can I ...", "should we ..."
REFERS_RE = re.compile(r"\b(it|this|that|they|them|this dish|that dish|the dish|the recipe)\b|វា|នេះ|នោះ|(ទេ|អត់|ឬទេ|ម៉េច|ម្តេច|ម្ដេច)\s*[?？]?\s*$", re.I)   # Khmer drops "it": "ហឹរទេ?" = "is it spicy?"
PLACE_RE = re.compile(r"\b(near|nearby|where|open|deliver|delivery|restaurant|restaurants|shop|place|places|buy|eat out|"
                      r"order|price|cheap|cost|wait|queue|get there|drive|walk|reservation|book)\b|នៅណា|ជិត|ហាង|ទិញ|បើក", re.I)


def equivalent_names(name):
    """Names of the same dish, for checking prices against actual menu items."""
    dish_id = _name_ids.get(name.strip().lower())
    return [alias for alias, identifier in _name_ids.items() if identifier == dish_id] if dish_id else []


def find_dish(text):
    """The dish a message names ('how do I make pad thai?' -> 'pad_thai'), or None."""
    if not _name_re:
        return None
    m = _name_re.search(text or "")
    return _name_ids.get(m.group(1).lower()) if m else None


# "what about pizza?", "how about amok instead?", "ចុះ pizza វិញ?": the user moves on to another dish
SWITCH_RE = re.compile(r"^\s*(?:(?:and|ok(?:ay)?|so|then)[\s,]+)?(?:what|how)\s+about\b|^\s*ចុះ", re.I)


def recipe_intent(text, has_dish=False):
    """What a recipe question asks, or None when it is not one (then the normal place search answers).
    has_dish: a dish is in focus (just recognised from a photo, or named in the message). Without one it is never a
    recipe question ("how do I make a reservation?")."""
    if not has_dish or not text:
        return None
    if ORIGIN_RE.search(text):                   # "where does amok come from?": about the dish, not a place
        return "other"
    if PLACE_RE.search(text):                    # "where can I buy pizza", "pizza open now": a place search
        return None
    for kind, rx in (("time", TIME_RE), ("ingredients", INGREDIENTS_RE), ("servings", SERVINGS_RE),
                     ("calories", CALORIES_RE), ("steps", STEPS_RE)):
        if rx.search(text):
            return kind
    if SWITCH_RE.search(text) and find_dish(text):    # "what about pizza instead?", "ចុះ pizza វិញ?": another dish = a new search
        return None
    # "can I use chicken instead?", "is it spicy?", "can I make lok lak without fish sauce?", "what does lok lak taste
    # like?", "is kuy teav healthy?": the AI answers from the dish's description and recipe
    if (OTHER_RE.search(text) or KNOW_RE.search(text)) and (REFERS_RE.search(text) or find_dish(text)
                                                            or ASKS_ME_RE.search(text)):
        return "other"
    return None


# "do u know amok?", "what is pad thai?", "tell me about lok lak", "អាម៉ុកជាអ្វី?": about the dish itself, not places
ABOUT_DISH_RE = re.compile(r"^\s*(?:(?:do|did)\s+(?:you|u|ya)\s+know|have\s+you\s+(?:ever\s+)?(?:heard\s+of|tried|eaten)|"
                           r"(?:ever\s+)?heard\s+of|what(?:'s|’s|\s+is|\s+are)|tell\s+me\s+(?:about|more\s+about)|"
                           r"explain|describe|what\s+kind\s+of\s+(?:food|dish)\s+is)\b|ជាអ្វី|ជាម្ហូបអ្វី|អ្វីទៅ|"
                           r"ស្គាល់.{0,30}(?:ទេ|អត់|ដែរ)|ប្រាប់(?:ខ្ញុំ)?(?:ពី|អំពី)", re.I)


BARE_FILLER_RE = re.compile(r"\b(the|a|an|please|pls|plz|dish|food|ok|okay|hmm+|um+|so)\b|ម្ហូប|សូម|ចុះ|វិញ", re.I)
# words that may stay around the dish in "do you know about pizza?", "what's kuy teav like?"
ABOUT_FILLER = {"the", "a", "an", "about", "of", "really", "actually", "exactly", "like", "called", "dish", "food",
                "please", "pls", "plz", "it", "this", "that", "one", "ok", "okay", "so", "hmm", "um", "s"}


def about_intent(text) -> str | None:
    """The dish a message asks about itself, or None (a recipe question, a place question, no dish named):
      "do u know amok?", "what is pad thai?", "អាម៉ុកជាអ្វី?"  -> what it is
      "kuy teav", "គុយទាវ?"  (just the dish's name)            -> what it is, too: places only once asked for
      "where can I eat kuy teav", "kuy teav near me", "cheap kuy teav", "kuy teav in BKK1" -> None (a place search)"""
    dish_id = find_dish(text)
    if not dish_id or PLACE_RE.search(text) or recipe_intent(text, True):
        return None
    if ABOUT_DISH_RE.search(text or ""):
        # other English words left = a place named after the dish: "do you know The Pizza Company?", "what is Burger
        # King?" (QA 10 Nov: they were explained as pizza / hamburger). Khmer wording varies too much to check this way.
        rest = _name_re.sub(" ", ABOUT_DISH_RE.sub(" ", text), count=1)
        extra = [w for w in re.findall(r"[a-z0-9]+", rest.lower()) if w not in ABOUT_FILLER]
        return None if extra else dish_id
    rest = BARE_FILLER_RE.sub(" ", _name_re.sub(" ", text, count=1))
    return dish_id if not re.search(r"[0-9A-Za-z\u1780-\u17ff]", rest) else None


# "what is this?", "what's it called?", "tell me about it", "នេះជាអ្វី?", "ម្ហូបនេះឈ្មោះអ្វី?" right after a photo
NAME_Q_RE = re.compile(r"\b(name of (this|it|that)|(its|it's|this|the) name|called|what (food|dish) is (this|it|that)|"
                       r"what (this|it|that) is)\b|"
                       r"ឈ្មោះអ្វី|ហៅថាអ្វី|ហៅអ្វី|ម្ហូបអ្វី|ជាអ្វី|អ្វីគេ|អីគេ", re.I)
FOCUS_FILLER = ABOUT_FILLER | {"is", "are", "what", "whats", "name", "kind", "type", "more", "me", "tell", "you", "can",
                               "could", "please", "exactly", "dish", "food", "plate", "thing", "that", "its"}
# Khmer words that may stand around "what is it": anything else ("លេខទូរស័ព្ទជាអ្វី?" = what is the phone number) is no
KH_FOCUS_FILLER_RE = re.compile(r"តើ|នេះ|នោះ|ហ្នឹង|វា|ម្ហូប|មុខ|ឈ្មោះ|ហៅថា|ហៅ|ជា|អ្វី|អី|គេ|ទៅ|បាទ|ចាស|សូម|ប្រាប់|ខ្ញុំ|"
                                r"ពី|អំពី|បន្តិច|[\s?？!។]")


def about_focus(text, focus) -> str | None:
    """The dish in focus (just recognised from a photo) when the message asks what it is, else None. Without this,
    "what is this?" after a photo of lok lak became "what is lok lak" and ran a place search (QA 15 Nov)."""
    if not focus or not text or find_dish(text) or PLACE_RE.search(text) or recipe_intent(text, True):
        return None
    if not (ABOUT_DISH_RE.search(text) or NAME_Q_RE.search(text)):
        return None
    rest = NAME_Q_RE.sub(" ", ABOUT_DISH_RE.sub(" ", text))
    extra = [w for w in re.findall(r"[a-z0-9]+", rest.lower()) if w not in FOCUS_FILLER]
    extra += re.findall(r"[\u1780-\u17ff]+", KH_FOCUS_FILLER_RE.sub("", text))
    return None if extra else focus     # "what is the best one?" is about places, not the dish


def about_answer(dish_id, lang="en", question="") -> str:
    """What the dish is: its name, the description (data/dish_knowledge.csv) and its source; nothing about places
    until the user asks where to eat it. "do you know amok?" starts with "Yes"."""
    t = TEXT.get(lang, TEXT["en"])
    asks_yes = re.search(r"\b(do|did)\s+(you|u|ya)\s+know|have\s+you\s+(ever\s+)?(heard|tried|eaten)|ស្គាល់", question or "", re.I)
    lead = t["about_yes" if asks_yes else "about_name"].format(dish=dish_name(dish_id, lang))
    about = about_text(dish_id, lang) or t["about_more" if dish_id in RECIPES else "about_places"]
    source = about_source(dish_id, lang)
    return f"{lead}\n\n{about}" + (f"\n\n{source}" if source else "")


WHERE_ONLY_RE = re.compile(r"^\s*(where|where's|any|is there|are there|find|show)\b|^\s*(near me|nearby|close by)\b|"
                           r"ញ៉ាំនៅណា|ទិញនៅណា|រកនៅណា|កន្លែងណា|ហាងណា|ជិតខ្ញុំ", re.I)


def resolve_reference(text, dish_id) -> str:
    """Puts the dish in focus into a question that only points at it:
    'where can I eat it near me?' after a photo of lok lak -> 'where can I eat lok lak near me?';
    'any place open now?' -> 'lok lak any place open now?'. A question that names another food is left alone."""
    if not dish_id or find_dish(text):
        return text
    name = search_words(dish_id)
    replaced = re.sub(r"\b(it|this|that|this dish|that dish|the dish|this food|that food)\b", name, text, count=1, flags=re.I)
    if replaced != text:
        return replaced
    return f"{name} {text}" if WHERE_ONLY_RE.search(text) else text


SUGGESTIONS = {   # the follow-up questions offered under a recognised dish (answered by /api/chat with the dish in focus)
    "en": {"steps": "How do I make it?", "time": "How long does it take to cook?", "places": "Where can I eat it near me?",
           "about": "What is it?"},
    "kh": {"steps": "ធ្វើម៉េច?", "time": "ប្រើពេលប៉ុន្មាននាទី?", "places": "ញ៉ាំនៅណា ជិតខ្ញុំ?", "about": "ម្ហូបនេះជាអ្វី?"},
}


SHORT_FACTS = ("time", "servings", "calories")      # one-line answers from the recipe: said in a sentence, no recipe card


def suggestions(dish_id, lang="en", skip=(), card=False) -> list:
    """card=True: the answer already shows the recipe card (steps, times, ingredients), so "how do I make it?" and "how
    long does it take?" would ask for what is on screen (found 15 Nov: each answer suggested the other). It offers what
    the card does not say instead: what the dish is, and where to eat it."""
    words = SUGGESTIONS.get(lang, SUGGESTIONS["en"])
    if card:
        return [words[k] for k in ("about", "places")]
    keys = (["steps", "time"] if dish_id in RECIPES else []) + ["places"]
    return [words[k] for k in keys if k not in skip]


EAT_OUT_RE = re.compile(r"\b(eat|try|get|find|buy|order)\b.*\b(in|at|around)\s+[A-Z]|\b(eat it|eat this|eat that|have it|"
                        r"try it|try this|get it|get this|buy it|buy this)\b|ញ៉ាំ|ទិញ|រក", re.I)


def question_kind(question) -> str:
    """For a question sent with a photo. Places are fetched only when the question asks for them.
      recipe  how to make it, how long, ingredients, can I use chicken instead…
      places  where to eat / buy it, near me, open now, delivery, price… (PLACE_RE), "can I try it in Siem Reap?"
      about   anything else: "what is this called?", "what is it?", "ឈ្មោះអ្វី?" -> the dish and what to ask next"""
    if recipe_intent(question, has_dish=True):
        return "recipe"
    if PLACE_RE.search(question) or EAT_OUT_RE.search(question):
        return "places"
    return "about"


def about_text(dish_id, lang="en") -> str:
    """What the dish is, in the user's language: data/dish_knowledge.csv (Wikipedia's first sentences, or our own
    text), else the description of our own (Khmer) recipe. Food.com descriptions are users' personal notes ("the pie
    I've made for years"), so they are never used. Khmer falls back to English when there is no checked translation."""
    k = KNOWLEDGE.get(dish_id) or {}
    if lang == "kh" and k.get("about_kh"):
        return k["about_kh"]
    if k.get("about_en"):
        return k["about_en"]
    r = RECIPES.get(dish_id) or {}
    if r.get("source", "").startswith("Klean Nham") and r.get("description"):
        return r["description"]
    return ""


def about_source(dish_id, lang="en") -> str:
    """'Source: [Wikipedia](…)' under a description from Wikipedia (its licence asks for it; machine-translated Khmer
    says so). '' for our own text."""
    k = KNOWLEDGE.get(dish_id) or {}
    if k.get("source") != "Wikipedia" or not k.get("source_url"):
        return ""
    t = TEXT.get(lang, TEXT["en"])
    translated = lang == "kh" and k.get("about_kh") and k.get("about_kh_by", "").startswith("machine")
    return t["about_source_tr" if translated else "about_source"].format(url=k["source_url"])


def recipe_prompt(question, r, lang, about="", dish="") -> str:
    """The AI's sources for a free question about a dish: what it is (data/dish_knowledge.csv) and its recipe."""
    parts = []
    if about:
        parts.append(f"ABOUT THE DISH ({dish}):\n{about}")
    if r:
        source = {"Food.com": "Food.com", "Wikipedia": "Wikipedia"}.get(r.get("source"), "a typical Cambodian home recipe")
        times = (f"Prep: {r['prep_minutes']} min. Cook: {r['cook_minutes']} min. Total: {r['total_minutes']} min. "
                 if r.get("total_minutes") else "Times: not given. ")
        parts.append(
            f"RECIPE ({source}): {r['recipe_title']} ({r['dish_name']})\n{times}"
            f"Serves: {r.get('servings') or 'not given'}. Calories per serving: {r.get('calories_per_serving') or 'not given'}.\n"
            "Ingredients:\n" + "\n".join(f"- {i}" for i in r["ingredients"]) + "\n"
            + ("Steps:\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(r["steps"], 1)) if r["steps"]
               else "Steps: not given."))
    return (
        "You answer a question about a dish using ONLY the text below (what the dish is, and its recipe). "
        f"Reply in {'Khmer' if lang == 'kh' else 'English'} in at most three short sentences, without lists. "
        "If it does not answer the question, answer from what is commonly known about this dish and start with "
        "\"Usually\" (or \"ជាទូទៅ\" in Khmer); if it is not commonly known, say in one sentence that you don't have "
        "that information yet. Never mention \"the text\" or \"the recipe below\". "
        "Never invent amounts, times, prices or history.\n\n" + "\n\n".join(parts) + f"\n\nQUESTION: {question}"
    )


def recipe_answer(question, dish_id, lang="en", model_id=None, full=False) -> dict:
    """The answer to a recipe question. Fixed questions (time, ingredients, servings, calories, steps) are answered
    from the data, without AI; other questions by the AI model from this recipe only.
    full=True (Telegram): the ingredients and steps are written out; the web app shows them in a recipe card.
    Returns {text, provider, model, label, focus}; focus = the part of the recipe card to open."""
    t = TEXT.get(lang, TEXT["en"])
    r = RECIPES.get(dish_id)
    facts = {"provider": "facts", "model": None, "label": None}
    kind = recipe_intent(question, has_dish=True) or "steps"      # a button or a place word: show the recipe
    about = about_text(dish_id, "en")                             # the model reads the English source text
    if kind == "other" and (r or about):          # a free question ("is it spicy?", "where does it come from?")
        try:
            answer, m = complete(recipe_prompt(question, r, lang, about, dish_name(dish_id, "en")), model_id)
            return {"text": as_sentences(answer), "provider": m["provider"], "model": m["id"], "label": m["label"],
                    "focus": None}
        except NoModelAnswered:                   # no AI: what the dish is, then the recipe card if there is one
            if not r:
                return {"text": about_answer(dish_id, lang), "focus": None, **facts}
    if not r:
        return {"text": t["no_recipe"].format(dish=dish_name(dish_id, lang)), "focus": None, **facts}
    title, n_steps = r["recipe_title"], len(r["steps"])
    total = fmt_minutes(r["total_minutes"], lang)
    lists = ""
    if kind == "time" and not r["total_minutes"]:      # an ingredients-only recipe (Wikipedia): no times to give
        text = t["time_unknown"].format(title=title)
    elif kind == "time":
        cook = r["cook_minutes"] or 0
        text = (t["time"] if cook else t["time_no_cook"]).format(
            title=title, total=total, prep=fmt_minutes(r["prep_minutes"], lang), cook=fmt_minutes(cook, lang))
        if r.get("servings"):
            text += t["serves"].format(n=r["servings"])
        wait = waiting(r)
        if wait:
            text += t["wait"].format(what=", ".join(t[w] for w in wait))
    elif kind == "ingredients":
        text = t["ingredients"].format(title=title, n=len(r["ingredients"]))
        lists = "\n" + "\n".join(f"- {i}" for i in r["ingredients"])
    elif kind == "servings":
        text = t["servings"].format(title=title, n=r["servings"]) if r.get("servings") else t["servings_unknown"].format(title=title)
    elif kind == "calories":
        cal = r.get("calories_per_serving")
        text = t["calories"].format(title=title, cal=cal) if cal else t["calories_unknown"].format(title=title)
    elif kind == "steps" and not n_steps:               # ingredients only: say so, show what there is
        kind = "ingredients"
        text = t["steps_none"].format(title=title, n=len(r["ingredients"]))
        lists = "\n" + "\n".join(f"- {i}" for i in r["ingredients"])
    elif kind == "steps":
        text = t["steps"].format(title=title, n=n_steps, total=total)
        lists = "\n" + "\n".join(f"{n}. {s}" for n, s in enumerate(r["steps"], 1))
    else:                                         # a free question no AI could answer (tried above)
        text = t["other"].format(title=title)
    return {"text": text + (lists if full else ""), "focus": kind if kind in ("ingredients", "steps") else None, **facts}
