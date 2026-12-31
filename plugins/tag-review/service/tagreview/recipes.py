"""From a tag name to "what should the AI look for".

A recipe has up to three sources:
  labels  JoyTag labels (it knows 5,813, named like on Danbooru)
  text    a sentence for SigLIP 2, which compares pictures with text
  nude    NudeNet classes (from Beta Safe's results, if that plugin is installed)
Every Stash tag gets a recipe automatically; the user can edit it on the Tags tab.
"""

import re

# Words in a tag's name. A * stands for any ending. The page shows all of these lists under Rules.
# FIXED cannot be switched off or allowed: minors and youth. The AI does not look for that, neither by a name nor by a sentence.
FIXED = ("teen*", "preteen*", "young*", "school*", "loli*", "shota*", "child*", "kid*", "toddler*", "baby*", "babies*", "minor*", "underage*",
         "jailbait", "barely legal", "little girl*", "little boy*")
# Not suggested by default. The user can switch each word off, add words, or allow a single tag.
WORDS = {
    # age, origin, family, who somebody is, how a picture came about
    "who": ("old", "older", "mature", "milf", "milfs", "cougar", "granny", "college", "student", "virgin", "innocent",
            "trans*", "shemale", "ladyboy", "femboy", "gay", "straight", "bi", "bisexual", "futanari",
            "asian", "latina", "latinas", "ebony", "black girl", "black on white", "white girl", "interracial", "bbc", "brazilian", "german",
            "japanese", "indian", "arab", "russian", "korean", "chinese", "thai", "european", "american",
            "mom", "mother", "mommy", "dad", "daddy", "son", "sister", "brother", "step*", "family", "cousin", "aunt", "wife", "husband",
            "girlfriend", "boyfriend", "friend", "friends", "ex", "irl", "hotwife", "homewrecker", "midget",
            "candid", "spy", "voyeur", "nudify", "leaked", "amateur"),
    # the file or the user's work
    "work": ("import", "unedited", "edit", "background", "for learning", "social media", "caption", "compilation", "audio only", "interactive",
             "virtual reality", "vr", "pmv", "hd", "4k", "1080p", "720p", "stream", "snapchat", "instagram", "onlyfans", "reddit", "erome*",
             "parody", "softcore", "hardcore", "erotica", "gonzo", "behind the scenes", "asmr", "music", "model", "babe", "babes", "sexy",
             "cute", "beautiful", "pretty", "adorable", "könnte"),
}


def _pattern(words, more=""):
    p = [re.escape(w).replace(r"\*", r"\w*") for w in words] + ([more] if more else [])
    return re.compile(r"\b(?:" + "|".join(p) + r")(?!\w)" if p else r"(?!)", re.I)


BAD_TEXT = _pattern(FIXED, r"\d+[ -]?(?:year|yr|yo)s?\b.*")              # and an age in years
# JoyTag labels that may never be used as a recipe
BAD_LABELS = {"child", "younger", "baby", "aged_down", "loli", "shota", "toddlercon", "lolicon", "shotacon", "age_difference",
              "school_swimsuit", "school_hat", "school_bag", "school_desk", "school_chair", "school"}

# name(s): labels ; sentence ; NudeNet classes
TABLE = """
beach: beach ; a photo taken at the beach
pool,swimming pool: pool, poolside ; a photo at a swimming pool
outdoor,outdoors,outside: outdoors ; a photo taken outdoors
nature: nature, outdoors ; a photo in nature
forest,woods: forest ; a photo in a forest
gym: ; a photo in a gym
car: car_interior, car, motor_vehicle ; a photo inside a car
shower: showering, shower_head ; a woman in the shower
bath,bathtub: bathtub, bathing ; a woman in a bathtub
bathroom: bathroom ; a photo in a bathroom
bedroom: bedroom ; a photo in a bedroom
bed: on_bed, bed ; a woman lying on a bed
couch,sofa: couch, on_couch ; a woman on a couch
kitchen: kitchen ; a photo in a kitchen
office: office_lady ; a photo in an office
hotel: ; a photo in a hotel room
sauna: onsen ; a woman in a sauna
hot tub,jacuzzi: ; a woman in a hot tub
boat,yacht: boat, ship ; a photo on a boat
plane,private jet: airplane ; a photo inside an airplane
public,public nudity: public_indecency ; a naked woman in a public street
public sex: public_indecency ; people having sex in public
locker room: locker ; a photo in a locker room
party,rave: ; a photo at a party in a club
lounge: ; a photo in a lounge
dungeon: ; a photo in a bdsm dungeon
oktoberfest: ; a photo at the oktoberfest
christmas: christmas, santa_costume, santa_hat ; a christmas photo
halloween: halloween ; a halloween photo
bikini: bikini ; a woman wearing a bikini
micro bikini: micro_bikini, string_bikini ; a woman wearing a micro bikini
swimsuit,one-piece,one piece: one-piece_swimsuit, swimsuit ; a woman wearing a one-piece swimsuit
panties: panties ; a woman wearing panties
pink panties: pink_panties ; a woman wearing pink panties
underwear: underwear, underwear_only ; a woman in underwear
lingerie,vintage lingerie: lingerie ; a woman wearing lingerie
thong,g-string: thong, g-string ; a woman wearing a thong
bra: bra ; a woman wearing a bra
sports bra: sports_bra ; a woman wearing a sports bra
no bra: no_bra ; a woman wearing no bra under her top
stockings,thigh highs,black stockings: thighhighs ; a woman wearing stockings
pantyhose,nylon: pantyhose ; a woman wearing pantyhose
fishnet,fishnets,fishnet stockings: fishnets, fishnet_legwear ; a woman wearing fishnet stockings
garter belt: garter_belt, garter_straps ; a woman wearing a garter belt
socks: socks ; a woman wearing socks
knee high stockings,tall socks: kneehighs ; a woman wearing knee-high socks
ankle socks: ankle_socks, socks ; a woman wearing ankle socks
leggings,yoga pants,gym leggings: leggings, yoga_pants ; a woman wearing leggings
leather leggings: leather_pants ; a woman wearing leather leggings
shorts,hot pants: shorts, short_shorts ; a woman wearing shorts
gym shorts,nike pro: bike_shorts, gym_shorts ; a woman wearing tight gym shorts
jeans: jeans, denim ; a woman wearing jeans
skirt: skirt ; a woman wearing a skirt
short skirt,mini skirt: miniskirt ; a woman wearing a very short skirt
plaid skirt: plaid_skirt ; a woman wearing a plaid skirt
leather skirt: ; a woman wearing a leather skirt
dress,tight dress,mini dress: dress ; a woman wearing a dress
summer dress: sundress ; a woman wearing a summer dress
bodysuit,catsuit: bodysuit ; a woman wearing a bodysuit
corset: corset ; a woman wearing a corset
latex: latex ; a woman wearing latex
leather: leather ; a woman wearing leather
pvc: latex ; a woman wearing shiny pvc
crop top: crop_top ; a woman wearing a crop top
tank top: tank_top ; a woman wearing a tank top
robe: bathrobe, robe ; a woman wearing a robe
pajamas: pajamas ; a woman wearing pajamas
gloves: gloves ; a woman wearing gloves
boots: boots ; a woman wearing boots
thigh high boots: thigh_boots ; a woman wearing thigh-high boots
high heels,woman's heels,louboutin shoes: high_heels ; a woman wearing high heels
sneakers: sneakers ; a woman wearing sneakers
glasses: glasses ; a woman wearing glasses
sunglasses: sunglasses ; a woman wearing sunglasses
mask: mask ; a person wearing a mask
collar,bondage collar: collar ; a woman wearing a collar
necklace: necklace ; a woman wearing a necklace
earrings: earrings ; a woman wearing earrings
uniform: uniform ; a woman wearing a uniform
cosplay,costume: cosplay ; a woman in a costume
maid,french maid: maid ; a woman dressed as a maid
nurse: nurse ; a woman dressed as a nurse
police: police_uniform, police ; a woman dressed as a police officer
secretary: office_lady, pencil_skirt ; a woman dressed as a secretary
stewardess: ; a woman dressed as a stewardess
bunny: playboy_bunny, rabbit_ears ; a woman in a bunny costume
dirndl,tracht: ; a woman wearing a dirndl
superhero: superhero ; a woman in a superhero costume
clown: ; a woman with clown makeup
see through,see-through,see-through bra: see-through ; a woman in see-through clothes
see through yoga pants: see-through ; a woman in see-through leggings
wet: wet, wet_clothes ; a wet woman
cameltoe: cameltoe ; a close-up of a cameltoe in tight pants
whale tail: ; a thong visible above the pants
upskirt,upskirt no panties: upskirt ; an upskirt photo
downblouse: downblouse ; a view down a woman's blouse
cleavage: cleavage ; a woman showing cleavage
clothed,non nude: ; a fully dressed woman
nude,nudist: completely_nude, nude ; a completely naked woman
topless: topless, nipples ; a topless woman ; FEMALE_BREAST_EXPOSED
bottomless: bottomless ; a woman naked from the waist down
undressing,striptease: undressing ; a woman taking off her clothes
blonde,blond hair,blonde hair: blonde_hair ; a woman with blonde hair
brunette,brown hair: brown_hair ; a woman with brown hair
black hair: black_hair ; a woman with black hair
redhead,red hair: red_hair, orange_hair ; a woman with red hair
blue hair: blue_hair ; a woman with blue hair
short hair: short_hair ; a woman with short hair
curly: curly_hair ; a woman with curly hair
ponytail: ponytail ; a woman with a ponytail
pigtails: twintails ; a woman with pigtails
braids: braid, twin_braids ; a woman with braided hair
bangs: bangs ; a woman with bangs
space buns: double_bun ; a woman with two hair buns
tattoo,tattooed woman,heavily tattooed: tattoo ; a person with tattoos
piercing: piercing ; a person with piercings
nipple piercing,pierced nipples: nipple_piercing, nipple_rings ; pierced nipples
navel piercing: navel_piercing ; a navel piercing
nose piercing: nose_piercing ; a nose piercing
freckles: freckles ; a woman with freckles
tanlines: tanlines ; a woman with tan lines
tanned: tan, dark_skin ; a woman with tanned skin
pale: pale_skin ; a woman with pale skin
abs: abs ; a woman with visible abs
fitness body,fit,athletic,athlete,athletic woman,fitness: toned, muscular_female, abs ; an athletic, toned woman
skinny: skinny ; a very slim woman
chubby,bbw,thick,curvy: plump, thick_thighs ; a curvy, chubby woman
pawg,fat ass,bubble butt: huge_ass, wide_hips ; a woman with a very big butt ; BUTTOCKS_EXPOSED
hairy: female_pubic_hair, pubic_hair ; a woman with pubic hair
shaved: ; a shaved vagina
pregnant: pregnant ; a pregnant woman
lipstick: lipstick ; a woman with bright lipstick
red nails: red_nails ; red fingernails
big tits,fake tits: large_breasts, huge_breasts ; a woman with big breasts
huge tits: huge_breasts, gigantic_breasts ; a woman with huge breasts
small tits,tiny tits: small_breasts, flat_chest ; an adult woman with small breasts
natural tits,saggy tits: hanging_breasts, sagging_breasts ; a woman with natural hanging breasts
perky tits: perky_breasts ; a woman with perky breasts
nipples,erect nipples,hard nipples: nipples, covered_nipples ; visible nipples ; FEMALE_BREAST_EXPOSED
ass,hot ass,tight ass: ass ; a photo of a woman's butt ; BUTTOCKS_EXPOSED
asshole,butthole: anus ; a close-up of an anus ; ANUS_EXPOSED
pussy,vagina: pussy ; a photo of a vagina ; FEMALE_GENITALIA_EXPOSED
open pussy,spread pussy,spreading: spread_pussy ; a woman spreading her vagina
spread legs: spread_legs ; a woman with spread legs
wet pussy,juicy pussy: pussy_juice ; a wet vagina
feet,foot fetish,barefoot: feet, barefoot ; a photo showing bare feet ; FEET_EXPOSED
soles: soles ; the soles of a woman's feet
legs,leg fetish: legs, bare_legs ; a photo of a woman's legs
thick thighs: thick_thighs ; a woman with thick thighs
armpit,armpits,armpit fetish,smooth armpits: armpits ; a woman with raised arms showing her armpits ; ARMPITS_EXPOSED
big cock: large_penis, penis ; a photo of a big penis ; MALE_GENITALIA_EXPOSED
face: ; a close-up of a woman's face
close up: close-up ; a close-up photo
eye contact: looking_at_viewer ; a woman looking into the camera
tongue: tongue_out ; a woman sticking out her tongue
ahegao: ahegao ; a woman with rolled eyes and her tongue out
middle finger,flip off: middle_finger ; a woman showing the middle finger
selfie: selfie, holding_phone ; a woman taking a selfie
mirror: mirror, reflection ; a woman in front of a mirror
smoking: smoking, cigarette ; a woman smoking
weed: smoking ; a person smoking weed
food: food ; a photo with food
kissing: kiss, french_kiss ; two people kissing
couple: couple, hetero ; a couple
lesbian,girl on girl: yuri ; two women having sex with each other
threesome,ffm,mmf: threesome, ffm_threesome, mmf_threesome ; three people having sex
threesome (bgg): ffm_threesome ; one man and two women having sex
foursome,groupsex,orgy: group_sex, orgy ; a group of people having sex
gangbang,reverse gangbang,blowbang: gangbang, multiple_penises ; a gangbang
group: multiple_girls ; a group of women
sex,vaginal sex: vaginal, sex ; a man and a woman having sex
blowjob,sucking cock,oral sex: fellatio ; a woman giving a blowjob
deepthroat,throat fucking,face fuck: deepthroat, irrumatio ; a woman deepthroating a penis
sloppy blowjob: saliva, fellatio ; a messy blowjob with a lot of saliva
double blowjob: multiple_fellatio ; two women giving a blowjob
handjob,tugjob: handjob ; a woman giving a handjob
double handjob: double_handjob ; a two-handed handjob
footjob: footjob ; a footjob
titjob: paizuri ; a penis between a woman's breasts
pussy licking,eating pussy: cunnilingus ; a person licking a vagina
rimming,ass eating,ass licking: anilingus ; a person licking an anus
69: 69 ; two people in the 69 position
missionary: missionary ; sex in the missionary position
doggy style,standing doggy style,from behind: doggystyle, sex_from_behind ; sex in the doggy style position
prone bone: prone_bone ; sex lying flat on the stomach
cowgirl,riding,girl on top: cowgirl_position, girl_on_top ; a woman riding a man
reverse cowgirl: reverse_cowgirl_position ; a woman riding a man with her back to him
spooning: spooning ; sex lying on the side
scissoring: tribadism ; two women scissoring
facesitting: sitting_on_face, facesitting ; a woman sitting on a person's face
anal,anal sex: anal ; anal sex
double penetration (dp): double_penetration ; a double penetration
fingering: fingering ; a person fingering a vagina
anal fingering: anal_fingering ; a finger in an anus
masturbation,pussy rubbing: female_masturbation, masturbation ; a woman masturbating
fisting: fisting ; fisting
creampie,vaginal creampie: cum_in_pussy ; semen dripping out of a vagina
anal creampie: cum_in_ass ; semen dripping out of an anus
cum,cumshot,sperm,cum covered: cum, cum_on_body ; semen on a woman's body
facial,cum on face: facial, bukkake ; semen on a woman's face
bukkake: bukkake ; many cumshots on a woman's face
cum on tits: cum_on_breasts ; semen on a woman's breasts
cum on ass: cum_on_ass ; semen on a woman's butt
cum on stomach: cum_on_stomach ; semen on a woman's belly
cum on pussy: cum_on_pussy, cum_on_body ; semen on a vagina
cum on feet: cum_on_feet ; semen on feet
cum in hair: cum_on_hair ; semen in a woman's hair
cum on clothes: cum_on_clothes ; semen on clothes
cum on tongue,cum in mouth,mouth full of cum,cum in open mouth: cum_in_mouth, cum_on_tongue ; semen in a woman's open mouth
squirting: female_ejaculation ; a woman squirting
dildo,riding dildo,dildo riding: dildo ; a dildo
dildo blowjob: dildo, licking ; a woman sucking a dildo
vibrator: vibrator ; a vibrator
butt plug: butt_plug, anal_object_insertion ; a butt plug
strap-on,pegging: strap-on ; a woman wearing a strap-on
fuckmachine,fucking machines,sexmachine: sex_machine ; a sex machine
toys: sex_toy ; sex toys
fleshlight: ; a fleshlight masturbator
condom: condom, used_condom ; a condom
chastity cage,cage,male chastity: chastity_cage ; a penis locked in a chastity cage
bdsm,submission,submissive: bdsm ; a bdsm scene
bondage,tied up: bondage, bound ; a tied up woman
gags,ring gag,tape gag: gag, ball_gag, tape_gag ; a woman wearing a gag
femdom,domination,female domination,dominatrix,mistress: femdom ; a dominatrix
spanking: spanked, spanking ; a woman being spanked
choking: strangling ; a hand around a woman's throat
pissing,pee,golden shower: peeing ; a person peeing
massage,erotic massage: ; a woman getting a massage
oiled,oil: oil, shiny_skin ; a woman with oiled, shiny skin
sweaty: sweat ; a sweaty woman
spitting,drool: drooling, saliva ; a woman drooling
bent over: bent_over ; a woman bending over
ass up,face down ass up: top-down_bottom-up, ass ; a woman with her butt up in the air
on her knees,kneeling: kneeling ; a woman kneeling
legs up,feet up: legs_up, feet_up ; a woman lying with her legs up
crossed legs: crossed_legs ; a woman sitting with crossed legs
pov,male - pov: pov ; a photo from the man's point of view
doggy style - pov: sex_from_behind, pov ; doggy style sex from the man's point of view
cowgirl - pov: cowgirl_position, pov ; a woman riding a man, from the man's point of view
missionary - pov: missionary, pov ; missionary sex from the man's point of view
blowjob - pov: fellatio, pov ; a blowjob from the man's point of view
handjob - pov: handjob, pov ; a handjob from the man's point of view
cfnm: clothed_female_nude_male ; a dressed woman and a naked man
sports,training,workout: ; a woman doing sports
yoga: ; a woman doing yoga
tennis: tennis_racket ; a woman playing tennis
golf: ; a woman playing golf
running: running ; a woman running
ballet,ballerina: ballerina ; a ballet dancer
gymnast: ; a gymnast
twerking,grinding: ; a woman shaking her butt
bicycle: bicycle ; a woman with a bicycle
horse: horse ; a woman with a horse
goth: goth_fashion ; a goth woman
drawn,comic: comic, monochrome ; a drawing or comic
ai: ; an ai generated image
retro,vintage: ; a vintage photo from the 1970s
censored: censored, mosaic_censoring, bar_censor ; a censored photo
sleeping: sleeping ; a sleeping woman
body writing: body_writing ; words written on skin
""".strip()


def _norm(name):
    n = re.sub(r"\((female|woman|women|girl|male)\)", " ", name.lower())
    n = re.sub(r"[^\w\s'()+-]", " ", n)
    return re.sub(r"\s+", " ", n).strip(" -_'")


def _parse():
    out = {}
    for line in TABLE.splitlines():
        names, _, rest = line.partition(":")
        part = [p.strip() for p in rest.split(";")]
        rec = {"labels": [x.strip() for x in part[0].split(",") if x.strip()], "text": part[1] if len(part) > 1 else "",
               "nude": [x.strip() for x in part[2].split(",")] if len(part) > 2 and part[2] else []}
        for n in names.split(","):
            out[_norm(n)] = rec
    return out


KNOWN = _parse()


def clean_words(words):
    """Words typed in by the user, written the way _norm() writes names. Raises ValueError with a reason the page can show."""
    out = []
    for w in words:
        w = re.sub(r"\s+", " ", re.sub(r"[^\w\s'*-]", " ", str(w).lower())).strip(" -_'")
        if len(w) > 40 or not re.fullmatch(r"\w[\w '-]*\w\*?", w):
            raise ValueError("A word needs 2 to 40 letters or digits, and a * only at the end.")
        if w not in out:
            out.append(w)
    if len(out) > 300:
        raise ValueError("Too many words.")
    return out


class Rules:
    """The words the user can change. off: words of WORDS that do not count any more, own: added words."""
    def __init__(self, off=(), own=()):
        self.own = _pattern(own)
        self.who, self.work = (_pattern([w for w in WORDS[k] if w not in off]) for k in ("who", "work"))


DEFAULT = Rules()


def why_never(name, aliases=(), rules=DEFAULT):
    """Reason why the AI does not suggest this tag by itself ("locked" / "own" / "who" / "work"), or ""."""
    n = _norm(name)
    if BAD_TEXT.search(n):
        return "locked"
    if rules.own.search(n):                             # the user's words also count for the tags in TABLE
        return "own"
    if n in KNOWN:
        return ""
    why = "who" if rules.who.search(n) else "work" if rules.work.search(n) else ""
    if not why and (DEFAULT.who.search(n) or DEFAULT.work.search(n)) and not can_allow(name, aliases):
        return "locked"                                 # its word is switched off, but an alias is about minors
    return why


def can_allow(name, aliases=()):
    """May the user allow a tag that why_never() blocks? Aliases count too, because auto() looks for them as well."""
    return not any(BAD_TEXT.search(x) for a in (name, *(aliases or ())) for x in (a, _norm(a)))


def auto(name, aliases, vocab):
    """Recipe for a tag name. vocab: set of JoyTag labels. how = "both", "label" or "text"."""
    keys = [_norm(name)] + [_norm(a) for a in aliases or []]
    rec = next((KNOWN[k] for k in keys if k in KNOWN), None)
    if rec is None:
        lab = []
        for k in keys:
            u = k.replace(" ", "_")
            for c in (u, u + "s", u.rstrip("s"), u.replace("-", "_")):
                if c in vocab and c not in BAD_LABELS and c not in lab:
                    lab.append(c)
        rec = {"labels": lab[:3], "text": "a photo of " + _norm(name), "nude": []}
    return {"labels": [x for x in rec["labels"] if x in vocab and x not in BAD_LABELS], "text": rec["text"], "nude": list(rec["nude"])}


def check(rec, vocab):
    """Clean a recipe typed in by the user. Raises ValueError with a reason the page can show."""
    labels = [str(x).strip().lower().replace(" ", "_") for x in rec.get("labels") or [] if str(x).strip()]
    bad = [x for x in labels if x not in vocab]
    if bad:
        raise ValueError("JoyTag does not know: " + ", ".join(bad))
    text = re.sub(r"\s+", " ", str(rec.get("text") or "")).strip()[:200]
    if BAD_TEXT.search(text) or any(x in BAD_LABELS for x in labels):
        raise ValueError("The AI does not look for age or for minors.")
    if not labels and not text:
        raise ValueError("Give at least one label or a sentence.")
    return {"labels": labels[:6], "text": text, "nude": [str(x) for x in rec.get("nude") or []][:4]}
