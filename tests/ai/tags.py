"""Photo tags on COCO val2017 photos: is each tag borne out by the five captions people wrote or the objects they marked?"""
import io, json, random, re, sys, time, zipfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np, requests
from PIL import Image
sys.path.insert(0, "/app")
from onenas import photo_tags as T, pictures
WORD = {"beach": "beach|shore|sand", "ocean": "ocean|sea|wave|surf|beach|water", "lake": "lake|water|pond|river", "river": "river|water|stream|lake|creek|canal", "waterfall": "waterfall|falls", "mountains": "mountain|hill|slope|cliff",
 "forest": "forest|wood|tree|jungle", "desert": "desert|sand|dirt|arid|dry", "snow": "snow|ski", "sunset": "sunset|sunrise|dusk|sun |dawn|evening|orange sky", "night sky": "night|star", "flowers": "flower|rose|bouquet|tulip|vase", "garden": "garden|plant|yard|flower|vegetable|bush",
 "field": "field|grass|pasture|meadow", "city": "city|skyline|building|downtown|urban|skyscraper", "street": "street|road|sidewalk|intersection|crosswalk", "building": "building|tower|house|church|castle|structure", "house": "house|home|building|porch|cottage", "bridge": "bridge",
 "church": "church|cathedral|steeple|tower|temple", "kitchen": "kitchen|stove|oven|refrigerator|fridge|microwave", "bathroom": "bathroom|toilet|sink|bath|shower|restroom|urinal", "bedroom": "bed", "living room": "living|couch|sofa|room", "roof": "roof",
 "tools": "tool|scissor|hammer|drill|wrench|knife", "dog": "dog|pupp", "cat": "cat|kitten", "bird": "bird|duck|geese|goose|gull|owl|parrot|pigeon|swan|eagle|crane|hawk|pelican|chicken|rooster", "horse": "horse|pony", "fish": "fish|shark|seafood|salmon|tuna", "cow": "cow|cattle|bull|calf|ox",
 "food": "food|plate|meal|pizza|sandwich|salad|dish|dinner|breakfast|lunch|fruit|vegetable|meat|bread|soup|rice|pasta|burger|fries|broccoli|chicken|dessert|cake|bowl|hot dog|donut", "cake": "cake|cupcake|dessert|pastr|muffin|pie", "coffee": "coffee|cup|mug|latte|tea|espresso|cappuccino",
 "drinks": "drink|wine|beer|glass|bottle|beverage|juice|cocktail|soda|cup", "birthday": "birthday|cake|candle|party|celebrat", "wedding": "wedding|bride|groom|married|marri", "graduation": "graduat", "christmas": "christmas|santa|holiday", "fireworks": "firework", "concert": "concert|stage|band|music|guitar|perform|sing",
 "people": "people|men|women|group|crowd|family|friends|children|kids|boys|girls|players|couple|person", "portrait": "man|woman|boy|girl|person|lady|guy|child|kid|face|selfie|baby|teen", "baby": "baby|infant|toddler|child|newborn", "car": "car|vehicle|taxi|van|automobile|suv", "truck": "truck|pickup|van", "motorcycle": "motorcycle|motor bike|motorbike|scooter|moped|biker",
 "bicycle": "bicycle|bike|cycl", "boat": "boat|ship|canoe|kayak|sail|yacht|ferry", "airplane": "plane|jet|aircraft|airliner", "train": "train|locomotive|rail|subway|tram", "rocket": "rocket", "sports": "baseball|tennis|soccer|football|player|game|frisbee|basketball|ball|bat|racket|skate|hockey|rugby|volleyball|sport|ski|snowboard|surf|court",
 "swimming": "swim|pool", "hiking": "hik|trail|backpack|mountain", "camping": "camp|tent", "fishing": "fishing|fisherm|fish", "playground": "playground|swing|slide|park", "receipt": "receipt", "document": "paper|document|letter|page|form", "screenshot": "screen|computer|monitor|website|phone", "whiteboard": "whiteboard|white board|board",
 "sign": "sign", "book": "book|magazine|novel", "map": "map", "computer": "computer|laptop|monitor|keyboard|desktop|screen|mouse", "toys": "toy|teddy|doll|stuffed|lego|figur", "clothes": "cloth|shirt|dress|suit|tie|jacket|closet|wear|hat|coat|shoe", "artwork": "paint|art|mural|drawing|statue|sculpture|picture|graffiti", "furniture": "furniture|chair|table|couch|sofa|desk|dresser|cabinet|bench|bed|room"}
OBJ = {"dog": "dog", "cat": "cat", "bird": "bird", "horse": "horse", "cow": "cow", "cake": "cake", "car": "car", "truck": "truck", "motorcycle": "motorcycle", "bicycle": "bicycle", "boat": "boat", "airplane": "airplane", "train": "train", "book": "book", "computer": "laptop"}
pictures.download()
z = zipfile.ZipFile(io.BytesIO(requests.get("http://images.cocodataset.org/annotations/annotations_trainval2017.zip", timeout=600).content))
caps, objs = {}, {}
for a in json.loads(z.read("annotations/captions_val2017.json"))["annotations"]: caps[a["image_id"]] = caps.get(a["image_id"], "") + " " + a["caption"].lower()
d = json.loads(z.read("annotations/instances_val2017.json")); names = {c["id"]: c["name"] for c in d["categories"]}
area = {i["id"]: i["width"] * i["height"] for i in d["images"]}
big = {}
for a in d["annotations"]:
    objs.setdefault(a["image_id"], set()).add(names[a["category_id"]])
    k = (a["image_id"], names[a["category_id"]]); big[k] = max(big.get(k, 0), a["area"] / area[a["image_id"]])
ids = sorted(caps); random.seed(5); seen = set(random.sample(ids, 2500)); ids = [i for i in ids if i not in seen]
get = lambda i: Image.open(io.BytesIO(requests.get(f"http://images.cocodataset.org/val2017/{i:012d}.jpg", timeout=60).content)).convert("RGB")
V, t = [], 0.0
with ThreadPoolExecutor(16) as ex:
    for k in range(0, len(ids), 100):
        ims = list(ex.map(get, ids[k:k+100])); s = time.time()
        for j in range(0, len(ims), 8): V += pictures.image_vectors(ims[j:j+8])
        t += time.time() - s
print(f"{t/len(ids)*1000:.0f} ms a photo")
V = np.array(V); tag = list(T.THINGS); M = np.array([pictures.text_vector(p) for p in T.THINGS.values()]); S = V @ M.T
def true(i, g): return bool(re.search(rf"\b(?:{WORD[g]})", caps[i])) or OBJ.get(g) in objs.get(i, ())
def run(S, lo, close, out, bias=None):
    good = bad = none = 0; by = {}
    for r, i in enumerate(ids):
        s = S[r]; b = s.max()
        if b < lo or b - np.median(s) < out: none += 1; continue
        for j in [j for j in s.argsort()[::-1][:3] if s[j] >= max(lo, b - close)]:
            ok = true(i, tag[j]); good += ok; bad += not ok; x = by.setdefault(tag[j], [0, 0, []]); x[0] += ok; x[1] += not ok
            if not ok and len(x[2]) < 2: x[2].append(caps[i].split(".")[0].strip()[:70])
    return good, bad, none, by
g, b, n, by = run(S, T.MIN, T.CLOSE, T.STANDS_OUT); print(f"FINAL {g/(g+b):.1%} right of {g+b} tags, {n/len(ids):.0%} of {len(ids)} photos without")
for k, x in sorted(by.items(), key=lambda x: -x[1][1]): print(f"  {k:12} {x[0]:4} right {x[1]:4} wrong", x[2])
