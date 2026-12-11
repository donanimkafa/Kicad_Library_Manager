"""Find installed footprint candidates from supplier package designations."""

import re


FAMILY = re.compile(
    r"(?<![a-z0-9])(?:(\d+)\s*[- ]\s*)?"
    r"(sot|sod|to|tssop|htssop|ssop|msop|soic|sop|tqfp|lqfp|[vw]?qfn|[tw]?dfn|dip|so)"
    r"\s*[-_ ]?\s*(\d+)?(?![a-z0-9])", re.I)
SIZES = {"01005": "0402", "0201": "0603", "0402": "1005", "0603": "1608",
         "0805": "2012", "1206": "3216", "1210": "3225", "2010": "5025", "2512": "6332"}
PACKAGE_FIELDS = {"kılıf", "package", "packagecase", "supplierdevicepackage", "casecode"}


def package_candidates(product, entries):
    details = product.details
    package = " ".join(str(v) for k, v in details.items() if v and
                       re.sub(r"[\s/()-]", "", str(k).lower()) in PACKAGE_FIELDS)
    description = " ".join(filter(None, (product.description, details.get("Ayrıntılı açıklama"),
                                          details.get("Kategori"))))
    for source in (package, description):
        family = FAMILY.search(source)
        if family:
            prefix_count, name, number = family.groups()
            name = name.upper()
            number = number or prefix_count
            family_names = {"SOP": ("SOP", "SOIC", "SO"), "SO": ("SO", "SOIC", "SOP")}.get(name, (name,))
            if number:
                ranked = []
                variant = re.match(r"[-_](\d+)(?![A-Z0-9.])", source[family.end():], re.I)
                dimensions = re.search(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)", source, re.I)
                exposed_pad = bool(re.search(r"exposed\s+pad|\b\d*ep\b", source, re.I))
                for entry in entries:
                    footprint = entry.partition(":")[2].upper()
                    match = FAMILY.search(footprint)
                    if match and match[2].upper() in family_names and match[3] == number:
                        tail = footprint[match.end():]
                        if variant and name in ("SOT", "TO") and not re.match(
                                rf"[-_]{variant[1]}(?![A-Z0-9.])", tail):
                            continue
                        body = re.search(r"(\d+(?:\.\d+)?)X(\d+(?:\.\d+)?)MM", tail)
                        if dimensions and body and tuple(map(float, dimensions.groups())) != tuple(map(float, body.groups())):
                            continue
                        has_ep = bool(re.search(r"[-_]\d*EP\b|[-_]\d*EP_", tail))
                        ranked.append((match[2].upper() != name, bool(dimensions and not body),
                                       has_ep != exposed_pad, match.start() != 0, bool(tail),
                                       "HANDSOLDER" in footprint, "THERMALVIAS" in footprint, entry))
                return package or family.group().strip(), [row[-1] for row in sorted(ranked)]
        for size in re.finditer(r"(?<!\d)(\d{4,5})(?!\d)(\s*metric)?", source, re.I):
            code = size[1]
            if size[2]:
                code = next((inch for inch, metric in SIZES.items() if metric == code), None)
            if code not in SIZES:
                continue
            libraries = {"resistor": "Resistor_SMD", "capacitor": "Capacitor_SMD",
                         "inductor": "Inductor_SMD", "led": "LED_SMD"}
            library = next((lib for word, lib in libraries.items() if re.search(
                rf"\b{word}s?\b", description, re.I)), None)
            marker = f"_{code}_{SIZES[code]}Metric".lower()
            matches = [entry for entry in entries if marker in entry.lower() and
                       (not library or entry.startswith(library + ":"))]
            return size.group().strip(), sorted(matches, key=lambda e: ("handsolder" in e.lower(), e))
    return package, []
