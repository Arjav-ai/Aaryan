"""Court surface for a tournament (ESPN does not give it). Keyword lists from the usual tour calendar; anything not listed is hard court
(including indoor hard). Wrong labels cost accuracy but cannot break anything: the surface rating is blended in, not trusted alone."""
CLAY = ["roland garros", "monte-carlo", "barcelona", "madrid", "internazionali", "hamburg", "geneva", "hassan ii", "bmw open", "tiriac", "fayez sarofim",
        "rio open", "argentina open", "chile open", "estoril", "gstaad", "nordea open", "generali open", "croatia open", "umag", "charleston", "colsanitas",
        "porsche tennis", "oeiras", "solgiron", "saint malo", "saint-malo", "parma", "strasbourg", "lalla meryem", "clarins", "puglie", "makarska", "valencia",
        "grado", "iasi", "porto open", "palermo", "prague", "warsaw", "san sebastian", "triglav", "tolentino", "caldas", "montreux", "dubrovnik",
        "istanbul", "brescia", "figueira", "kitzb", "antalya", "belem", "curitiba", "rio ladies", "cali open", "quito", "tucum", "engie open", "sp open",
        "grand est open", "villa de madrid", "memorial eugenio fontana", "athens open", "mubadala citi dc open".replace("mubadala citi dc open", "zzz"),
        "internazionali di calabria", "roveret"]
GRASS = ["wimbledon", "hsbc championships", "libéma", "libema", "terra wortmann", "mallorca", "eastbourne", "boss open", "nottingham", "birmingham",
         "ilkley", "berlin tennis", "bad homburg", "hall of fame", "surbiton", "queen"]


def surface(tournament: str) -> str:
    t = (tournament or "").lower()
    if "indoor" in t:
        return "hard"
    if any(k in t for k in GRASS):
        return "grass"
    if any(k in t for k in CLAY):
        return "clay"
    return "hard"
