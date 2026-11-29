"""Country and world area of a quake, from its USGS place text, through one table.

World area = the UN M49 subregion of the country. Source: United Nations Statistics Division,
"Standard country or area codes for statistical use (M49)", geographic regions and subregions
(the subregion names and their members, written here from that list; names follow common USGS usage).
M49 lists Puerto Rico, Guam and the U.S. Virgin Islands apart from the United States, so they stay apart here.
M49 has no subregion for Antarctica or the oceans: Antarctica is its own area, an ocean is its own area.
M49 puts all of Russia in Eastern Europe; a Russian quake east of the Ural Mountains (about 60 E, the usual
Europe-Asia line) gets the area "Northern Asia" instead, so Kamchatka does not read as Europe.
Place text that names no country takes the first country, island group or ocean it names; else "Unknown".
"""
import re

UNKNOWN = "Unknown"
URALS_LON = 60  # Basis: the Ural Mountains, the usual Europe-Asia line

_SUBREGIONS = {
    "Northern Africa": "Algeria, Egypt, Libya, Morocco, Sudan, Tunisia, Western Sahara",
    "Eastern Africa": "Burundi, Comoros, Djibouti, Eritrea, Ethiopia, Kenya, Madagascar, Malawi, Mauritius, "
                      "Mayotte, Mozambique, Reunion, Rwanda, Seychelles, Somalia, South Sudan, Uganda, Tanzania, "
                      "Zambia, Zimbabwe",
    "Middle Africa": "Angola, Cameroon, Central African Republic, Chad, Republic of the Congo, "
                     "Democratic Republic of the Congo, Equatorial Guinea, Gabon, Sao Tome and Principe",
    "Southern Africa": "Botswana, Eswatini, Lesotho, Namibia, South Africa",
    "Western Africa": "Benin, Burkina Faso, Cabo Verde, Côte d'Ivoire, Gambia, Ghana, Guinea, Guinea-Bissau, "
                      "Liberia, Mali, Mauritania, Niger, Nigeria, Saint Helena, Senegal, Sierra Leone, Togo",
    "Caribbean": "Anguilla, Antigua and Barbuda, Aruba, Bahamas, Barbados, British Virgin Islands, Cayman Islands, "
                 "Cuba, Curacao, Dominica, Dominican Republic, Grenada, Guadeloupe, Haiti, Jamaica, Martinique, "
                 "Montserrat, Puerto Rico, Saint Barthelemy, Saint Kitts and Nevis, Saint Lucia, Saint Martin, "
                 "Saint Vincent and the Grenadines, Sint Maarten, Trinidad and Tobago, Turks and Caicos Islands, "
                 "U.S. Virgin Islands",
    "Central America": "Belize, Costa Rica, El Salvador, Guatemala, Honduras, Mexico, Nicaragua, Panama",
    "South America": "Argentina, Bolivia, Brazil, Chile, Colombia, Ecuador, Falkland Islands, French Guiana, Guyana, "
                     "Paraguay, Peru, Suriname, Uruguay, Venezuela, Bouvet Island, "
                     "South Georgia and the South Sandwich Islands",
    "Northern America": "Bermuda, Canada, Greenland, Saint Pierre and Miquelon, United States",
    "Central Asia": "Kazakhstan, Kyrgyzstan, Tajikistan, Turkmenistan, Uzbekistan",
    "Eastern Asia": "China, Hong Kong, Macao, North Korea, Japan, Mongolia, South Korea, Taiwan",
    "South-eastern Asia": "Brunei, Cambodia, Indonesia, Laos, Malaysia, Myanmar, Philippines, Singapore, Thailand, "
                          "Timor-Leste, Vietnam",
    "Southern Asia": "Afghanistan, Bangladesh, Bhutan, India, Iran, Maldives, Nepal, Pakistan, Sri Lanka",
    "Western Asia": "Armenia, Azerbaijan, Bahrain, Cyprus, Georgia, Iraq, Israel, Jordan, Kuwait, Lebanon, Oman, "
                    "Qatar, Saudi Arabia, Palestine, Syria, Turkey, United Arab Emirates, Yemen",
    "Eastern Europe": "Belarus, Bulgaria, Czechia, Hungary, Poland, Moldova, Romania, Russia, Slovakia, Ukraine",
    "Northern Europe": "Denmark, Estonia, Faroe Islands, Finland, Iceland, Ireland, Latvia, Lithuania, Norway, "
                       "Svalbard and Jan Mayen, Sweden, United Kingdom, Isle of Man, Jersey, Guernsey",
    "Southern Europe": "Albania, Andorra, Bosnia and Herzegovina, Croatia, Gibraltar, Greece, Italy, Kosovo, Malta, "
                       "Montenegro, North Macedonia, Portugal, San Marino, Serbia, Slovenia, Spain, Vatican City",
    "Western Europe": "Austria, Belgium, France, Germany, Liechtenstein, Luxembourg, Monaco, Netherlands, Switzerland",
    "Australia and New Zealand": "Australia, New Zealand, Norfolk Island",
    "Melanesia": "Fiji, New Caledonia, Papua New Guinea, Solomon Islands, Vanuatu",
    "Micronesia": "Guam, Kiribati, Marshall Islands, Micronesia, Nauru, Northern Mariana Islands, Palau",
    "Polynesia": "American Samoa, Cook Islands, French Polynesia, Niue, Pitcairn Islands, Samoa, Tokelau, Tonga, "
                 "Tuvalu, Wallis and Futuna",
    "Antarctica": "Antarctica",
}
AREA_OF = {c.strip(): area for area, names in _SUBREGIONS.items() for c in names.split(", ")}

OCEANS = ("Atlantic Ocean", "Pacific Ocean", "Indian Ocean", "Southern Ocean", "Arctic Ocean")
for _o in OCEANS:
    AREA_OF[_o] = _o

US_STATES = set("""Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|
Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|
Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|
Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|
Washington|West Virginia|Wisconsin|Wyoming|District of Columbia""".replace("\n", "").split("|"))
# USGS writes a state as its two-letter postal code in some places ("CA"); "MX" is its code for Mexico.
US_CODES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC "
               "ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split())
OTHER_CODES = {"MX": "Mexico"}
ALIASES = {"Timor Leste": "Timor-Leste", "East Timor": "Timor-Leste", "Burma": "Myanmar",
           "Czech Republic": "Czechia", "Macedonia": "North Macedonia", "Ivory Coast": "Côte d'Ivoire",
           "Cape Verde": "Cabo Verde", "Swaziland": "Eswatini", "Cote d'Ivoire": "Côte d'Ivoire",
           "Burma (Myanmar)": "Myanmar", "Congo": "Republic of the Congo", "Federated States of Micronesia": "Micronesia", "United States of America": "United States",
           "Vatican": "Vatican City"}
# Island groups and regions the feed names without a country; first match in the text wins.
PLACES = {"macquarie island": "Australia", "revilla gigedo": "Mexico", "south sandwich islands":
          "South Georgia and the South Sandwich Islands", "balleny": "Antarctica", "kuril": "Russia",
          "komandorsky": "Russia", "kermadec": "New Zealand", "aleutian": "United States",
          "andreanof": "United States", "rat islands": "United States", "fox islands": "United States",
          "bonin": "Japan", "izu": "Japan", "ryukyu": "Japan", "volcano islands": "Japan",
          "mariana islands": "Northern Mariana Islands", "loyalty islands": "New Caledonia",
          "santa cruz islands": "Solomon Islands", "new britain": "Papua New Guinea",
          "bougainville": "Papua New Guinea", "new ireland": "Papua New Guinea", "banda sea": "Indonesia",
          "molucca sea": "Indonesia", "halmahera": "Indonesia", "sumatra": "Indonesia", "java": "Indonesia",
          "sulawesi": "Indonesia", "celebes sea": "Indonesia", "philippine": "Philippines",
          "samoa islands": "Samoa", "galapagos": "Ecuador", "easter island": "Chile", "juan fernandez": "Chile",
          "azores": "Portugal", "canary islands": "Spain", "gulf of california": "Mexico",
          "gulf of alaska": "United States", "hindu kush": "Afghanistan", "ionian sea": "Greece",
          "aegean sea": "Greece", "tyrrhenian sea": "Italy", "adriatic sea": "Italy", "sea of japan": "Japan",
          "sea of okhotsk": "Russia", "taiwan region": "Taiwan", "northern california": "United States",
          "southern california": "United States", "central california": "United States"}
# An ocean named by a ridge, rise, rift or basin with no country; the first match wins, so the two-ocean
# ridges come first (a ridge between the Indian and Antarctic plates lies in the Southern Ocean).
OCEAN_WORDS = (("indian-antarctic", "Southern Ocean"), ("pacific-antarctic", "Southern Ocean"),
               ("atlantic-indian", "Southern Ocean"), ("scotia", "Southern Ocean"), ("drake passage", "Southern Ocean"),
               ("bouvet", "Southern Ocean"), ("antarctic", "Southern Ocean"), ("atlantic", "Atlantic Ocean"),
               ("reykjanes", "Atlantic Ocean"), ("pacific", "Pacific Ocean"), ("juan de fuca", "Pacific Ocean"),
               ("gorda", "Pacific Ocean"), ("chile rise", "Pacific Ocean"), ("cocos", "Pacific Ocean"),
               ("indian", "Indian Ocean"), ("carlsberg", "Indian Ocean"), ("arctic", "Arctic Ocean"),
               ("gakkel", "Arctic Ocean"), ("lomonosov", "Arctic Ocean"))

_NAMES = {n.lower(): n for n in AREA_OF if n not in OCEANS and n != "Georgia"}
_NAMES.update({a.lower(): c for a, c in ALIASES.items()})
_NAMES.update({s.lower(): "United States" for s in US_STATES if s != "Georgia"})
_NAMES.update(PLACES)
_NAMES_RE = re.compile(r"\b(" + "|".join(re.escape(k) for k in sorted(_NAMES, key=len, reverse=True)) + r")\b")
_PREFIX = re.compile(r"^\d+\s*km\s+[NSEW]{1,3}\s+of\s+", re.I)


def _exact(part, lon):
    """Country for a whole comma part ("Alaska", "CA", "Japan region"), or None."""
    p = part.strip()
    if p == "Georgia":
        return "Georgia" if lon is not None and lon > 20 else "United States"
    if p in US_STATES or p in US_CODES:
        return "United States"
    if p in OTHER_CODES:
        return OTHER_CODES[p]
    p = ALIASES.get(p, p)
    for q in (p, re.sub(r"\s+region$", "", p, flags=re.I)):
        q = ALIASES.get(q, q)
        if q in AREA_OF and q not in OCEANS:
            return q
    return None


def _scan(text):
    m = _NAMES_RE.search(text.lower())
    if m:
        return _NAMES[m.group(1)]
    t = text.lower()
    for word, ocean in OCEAN_WORDS:
        if word in t:
            return ocean
    return None


def locate(place, lon=None):
    """(country, area) for a USGS place text. lon only splits Georgia (state or country) and Russia (at the Urals)."""
    if not place or not place.strip():
        return UNKNOWN, UNKNOWN
    last = place.rsplit(",", 1)[1] if "," in place else _PREFIX.sub("", place)
    country = _exact(last, lon) or _scan(last)
    if country is None:
        return UNKNOWN, UNKNOWN
    if country == "Russia" and lon is not None and lon > URALS_LON:
        return country, "Northern Asia"
    return country, AREA_OF[country]
