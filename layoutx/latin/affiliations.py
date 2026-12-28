"""Extract written appointments from bylines, author notes and signatures."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from . import cover


def fold(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


def tidy(text):
    text = re.sub(r"\$?\s*\^\s*\{([^}]+)\}\s*\$?", r" \1 ", text)
    text = text.translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹∗", "0123456789*"))
    text = re.sub(r"(?i)\b(?:Autorisation HAL|HAL Authorization)\s*", "", text)
    return " ".join(text.replace("\xad", "").replace("\u200b", "").split()).strip(" |")


ORG = re.compile(
    r"(?i)(?<![^\W\d_])(?:universidad(?:e)?\b|universit[éèeyà]\b|universités (?=(?-i:[A-ZÀ-Ý][a-z]))|"
    r"faculdades?\b|facultad|facult[éy]\b|"
    r"institut(?:o|e)?\b|instituição\b|fondation\b|fundaç[aã]o\b|escola\b|[ée]cole\b|hospital\b|"
    r"santa casa|laborat[oó]rio|laboratoire|laboratory|pol[yíi]technique|"
    r"centro (?:universit[aá]rio|federal|[di]e |d[ao] |nacional |est[au]\w+ |brasileiro |tecnol[oó]gico|"
    r"oftalmol[oó]gico|especializado|hospitalar|educacional|m[ée]dico|cir[úu]rgico)|"
    r"centre (?:de |d[’']|national |r[ée]gional |hospitalier|universitaire|technique|fran[cç]ais)|"
    r"d[ée]partement |department of |departamento d[aeo] |unit[ée] (?:de |d[’']|mixte)|"
    r"station (?:de |d[’']|biologique|forestière)|service (?:de |d[’']|des |national )|"
    r"secr[ée]tariat |secretaria (?:d[aeo]|municipal|estadual|especial|nacional) |minist[éeè]r(?:io|e)|"
    r"associa(?:tion|ção) (?=(?-i:[A-ZÀ-ÖØ-Ý])|des |de |d[’'])|"
    r"dire[cç][aãt](?:o|ion) (?:de |d[’']|des |régionale|générale)|office (?:de |d[’']|national|fran[cç]ais)|"
    r"conservatoire |mus[ée]+um |[ée]quipe (?:de |d[’'])|agence (?:de |d[’']|nationale)|"
    r"conseil (?:g[ée]n[ée]ral|r[ée]gional|national)|[ée]tablissement |acad[ée]mi[ae] |"
    r"parc (?:naturel|national)|lyc[ée]e |museu |mus[ée]e |prefeitura |empresa brasileira |"
    r"chaire de |haut conseil |station exp[ée]rimentale |station centrale |"
    r"col[ée]gio (?-i:[A-Z])|banco do estado |inventaire forestier national|"
    r"commun[e]s foresti[èe]res |centre (?:arch[ée]ologique|nantais)|insectarium de |"
    r"centro di |union (?:nationale|r[ée]gionale)|direction g[ée]n[ée]rale des |"
    r"mission arch[ée]ologique|agro\s*paristech|sorbonne universit[ée]|aix[- ]marseille universit[ée]|"
    r"usda forest service|centre de recherche|kedge business school|landesamt f[üu]r |"
    r"cemagref\b|sorbonne nouvelle|acad[ée]mie de |[ée]coles? d[’']officiers|"
    r"esta[çc][aã]o experimental|servi[çc]o de |centre euro-|centre d['’]exp[ée]riment|"
    r"banco (?:central|do brasil|nacional)|empresa de pesquisa|cl[ií]nica (?:de |neurol[oó]gica)|"
    r"clinique (?:dermatologique|de )|medical college of |univ nacl |"
    r"curso de p[óo]s[- ]gradua[cç][aã]o em |centro de pesquisa |secretaria-executiva |"
    r"liga acad[eê]mica|servi[cç]o (?:e |de (?=[A-ZÀ-Ý]))|disciplina[s]? de |"
    r"programa de p[oó]s[- ]gradua[çc][aã]o |grupo de pesquisa |n[uú]cleo de (?:estudos|pesquisa)|"
    r"school of |college of |university of |research (?:institute|cent(?:re|er))|"
    r"i\.?\s*n\.?\s*r\.?\s*a\.?\b|c\.?\s*n\.?\s*r\.?\s*s\.?\b|c\.?\s*e\.?\s*a\.\b|"
    r"unit[ée] de recherche |[ée]cole nationale |unidade de (?:pesquisa|sa[úu]de|ensino)|maternidade (?-i:[A-Z])|"
    r"(?:fiocruz|embrapa|unicamp|unifesp|unesp|unirio|unifor|uniso|unb|ufrgs|usp)\b|"
    r"universit[aá]rio (?:de |d[ao] )|observatoire |commissariat [aà] |"
    r"institut polytechnique|conselho (?:federal|regional|nacional)|centre for |"
    r"pontif[ií]cia universidade|coll[eè]ge de |h[oô]pit(?:al|aux) |centre commun |"
    r"groupe de recherche |[ée]tablissement public |[ée]cole des |unit[ée] exp[ée]rimentale |"
    r"univ\.\s*(?:de |d[’']|[a-z])|univ[ée]rsit[äa]t\b|universit[àa] degli |c[âa]mara municipal )"
    r"|(?<![^\W\d_])(?-i:U(?:F[A-Z]{1,6}|E[A-Z]{1,5})|PUC(?:[/\-][A-Z]+)?|FGV|UnB|PUCRS|FEBRABAN|"
    r"FURG|IPUSP|ESALQ|BNDES|CNPq|EMBRAPA|UNESP|UFRJ|UNISINOS|INRAE|INSERM|"
    r"ONF|CEMAGREF|EHESS|INRS|CIRAD|INRIA|ORS[T]?OM|INSEE|UMR\s*\d{2,5}|INP|ENSA|CNAM|"
    r"ENS|IRD|IFREMER|ANSES|CRPF|CNPF|OFB|CEA|C\.N\.R\.F\.|BASF|CHU|CHRU|EFS|"
    r"(?:UR|EA)\s*\d{3,5}|CNAM|CETIOM|CNET|CNRF|ENGREF|FIOCRUZ|CONICET|ESPM|"
    r"UNIF[A-Z]+|UFMG|ESALQ|UFLA|UNIVALI|IPEA|UCB|IF[A-Z]{2,4}|FECAP|UFABC|"
    r"FACAMP|IUPERJ|CNEC|EMBAP|LPO|Ined|INED|Ineris|INERIS|Céreq|CRE[TN]-LOG|"
    r"INSA|CNES|LETI|LAPP|CNRM|IMFT|INPG|ISTEA|IUT|EDF|FMUSP|FFFCMPA|UCBN|"
    r"COFAZ|Irstea|IRSTEA|I\.N\.S\.A\.?|UCL|UNIL|PUC Minas|PPG[A-Z]{1,9}-U[A-Z]{1,8}|"
    r"INPA|FUA|RNBM|UMR\s+[A-Z]{2,6}(?:-[A-Z]+)?|CEMMC|IRHT|IrAsia|MARHP|Ferdi|"
    r"OFME|ESPI|LADYSS|CTFC|ESSEC|DEPS|DREES|ENESAD|AgroParisTech|UFR|"
    r"FEE|IAPAR|ABREM|[Il]EPE/UFRGS|UNISA|UNINOVE|Uninove|ISCMSP|FCMSCSP|"
    r"INSPÉ|Cnam|UPEC|ESIEE|CRA Gembloux|ONERA|LEMO|UNSA|SOFOEST|CELIS|ADEP|AntArea|"
    r"O\.N\.F\.?|D\.D\.A\.F\.?|I\.U\.T\.?|E\.N\.S\.?|L\.E\.SI\.R\.?|URA \d+|"
    r"UAR \d+|UMS \d+|CFEETK|CRAPE|LCF|IGARUN|IRIEC|Cirad|FoReLLIS|CNRS-ENS|"
    r"ENSAP|Ensap|Cemagref|ISDR|DGGN|CÉREQ|CEET|Inserm|INP|Lacth|"
    r"I\.N\.S\.E\.E\.?|C\.E\.A\.|LMD|ENSM\.SE|SIVOM|EconomiX|ADCCFF|MTDA)(?!\w)"
    r"|(?<![^\W\d_])(?:m[ée]t[ée]orologie nationale|groupe (?-i:[A-Z]{3,})|"
    r"chambre de (?:commerce|m[ée]tiers)|Sciences Po (?:Paris|Toulouse|Lyon|Bordeaux)|"
    r"comit[ée] (?:national|scientifique|d[eu] |EG)|bureau (?:des? |d[’'])|"
    r"centre (?:permanent|inffo)|service (?:r[ée]gional|patrimoine)|cit[ée] des (?:sciences|m[ée]tiers)|"
    r"agence (?-i:[A-Z]{3,})|soci[ée]t[ée] fran[cç]aise (?:des?|pour) |"
    r"espaces m[ée]diterran[ée]ens|for[êe]t m[ée]diterran[ée]enne|"
    r"cabinet des dessins|conservatoire (?:de|national)|"
    r"compagnie nationale |[ée]quipe (?=(?-i:[A-ZÀ-Ý][a-z]))|archives (?-i:[A-ZÀ-Ý])|"
    r"bezirksregierung |zentralmuseum |Forschungsinstitut |gendarmerie nationale|"
    r"groupe E\.D\.EN\.|[aá]rea de (?:obstetr[ií]cia|dehesa)|for[êe]t plus\b|"
    r"escola paulista|pol[oó] regional de pesquisa|ch[âa]teau de Versailles)"
    r"|(?<![^\W\d_])(?:ferme de recherches?|unit[ée] transversale de recherche|"
    r"agriculture et agro-alimentaire canada|[ée]lectricit[ée] de France|laboratoires de |"
    r"mestrado profissional em |unit[ée] de recherche |d[ée]l[ée]gation (?:générale|régionale)|"
    r"(?:service|groupe) (?:agronomique|hydrologique|forestier)|t[ée]l[ée]com Paris|"
    r"[ée]cole (?:nationale|normale)|[ée]quipe d['’]accueil |"
    r"(?:EA|U\.?A\.?) [A-Za-z]{2,6} [1-9]\d{2,3})"
)
ROLE = re.compile(
    r"(?i)\b(?:prof(?:a|ess(?:or(?:[ae]s?)?|eur|eure|eur[e]?s?|ional))?\.?|doctorant\w*|"
    r"doutor\w*|mestr(?:e|and\w*|a)|mestre|doct(?:eur|or\w*)|pesquisador\w*|"
    r"graduad\w*|graduand\w*|bolsista|acad[êe]mic[ao]|docente|alun[oa]|"
    r"orientador\w*|engenheir[oa]|[eé]tudiant\w*|enseignant\w*|ma[iî]tre de conf\w*|"
    r"charg[ée]e? de recherche|direct(?:eur|rice)|chercheur\w*|ing[ée]nieur\w*|"
    r"attach[ée]e?|pr[ée]sident|docteure?|r[ée]dacteur|agronom[oa]|"
    r"p[oó]s[- ]graduand\w*|ph\.?\s*d\.?|researcher|lecturer|coordenador\w*|"
    r"enfermeir[oa]s?|m[eé]dic[oa]s?|residente[s]?|advogad[ao]s?|dentista[s]?|"
    r"assistente|titular|economista|membro|especialista|nutricionista|fisioterapeuta|"
    r"ma[iî]tresse|conservat(?:rice|eur)|allocataire|agr[ée]g[ée]e?|charg[ée]e? d[’']études|"
    r"discente|bacharel|licencia[dt][oa]|soci[óo]log[ao]|sociologue|t[ée]cnic[oa]|"
    r"consultant[e]?|analyste|charg[ée]e?|enseign[eé]|chercheuse|coordinateur|"
    r"advogad[oa]|dipl[oô]m[ée]e?|orientand[oa]|ma[iî]tre|pesquisador(?:a|es)?)\b"
)
MARK = re.compile(
    r"^\s*[\[(]?\s*(?!(?:[A-Z]\.){2,})(\*{1,9}|†|‡|[•●★]|[1-9]\d?|[ivx]{1,5}(?=\.?\s+[A-ZÀ-Ý])|[IVX]{1,6}(?![A-Za-z])|"
    r"[IVX]{1,6}(?=Centro |Universi|Facul|Institu|Depart|Escola |Prof)|"
    r"[a-h](?=([.)\],]|\s*[A-ZÀ-ÖØ-Þ])))(?:\s*[\])–:.,-]\s*|\s+|(?=[A-ZÀ-ÖØ-Þ]))"
)
STOP = re.compile(
    r"(?i)^\s*(?:\d+[.)]?\s+)?(?:[Rr][ée]sum[ée]|resumo|resumen|abstract|summary|"
    r"palavra[s]?\b|keywords?\b|mots?[- ]cl[ée]s?|sinopse\b|introdu[cç]|"
    r"hist[oó]rico|objetivo[s]?|objectives?\b|objectif|background|avant.propos|"
    r"(?:the |our )(?:aim|study|present|purpose)|this (?:study|paper|work)|"
    r"re[çc]u le |aceit[oa] |recebid[oa]|received |[Rr][eé]f[eé]r[eê]ncias|bibliograph|"
    r"agradecimento|remerciement|note[s]?[:.]?$|[ÀAa]bstract\b)"
)
REJECT = re.compile(
    r"(?i)(?:\b(?:ISBN|ISSN)\b|(?:ed\.|[Vv]ol\.)\s*\d{1,3}|"
    r"\b(?:financiado|financiada|financiamento|patroc[ií]nio|aux[ií]lio financeiro|apoio financeiro|"
    r"[ae]gradecemos|agradeço|agradecem|agradece|remercions|remercient|remerciements)\b|"
    r"^(?:cf\.|ver\b|voir\b|artigo\b|trabalho (?:foi|realizado|apresentado|desenvolvido)|"
    r"(?:este|esse|esta|essa|le pr[ée]sent|cette|ce) |dispon[ií]vel em\b|adaptado de\b|"
    r"(?:copyright|©|[Ff]onte|[Ss]ource|[Qq]uadro|[Ff]igura|tabela|[Rr]evista\b)|https?://|www\.)|"
    r"\b(?:[Ee]ditora|[Pp]ress|[Pp]resses universitaires|[ée]ditions|[ée]diteur|"
    r"[ée]ditrice|acesso em|dispon[íi]vel em|consult[ée] le)\b|"
    r"\b(?:19\d\d|20[0-3]\d)[a-z]?[.,]?\s*(?:p\.|[Vv]\.|pp\.|[.;]?$))"
)
CONTACT = re.compile(
    r"(?i)\s*(?:(?:e[-–.\s]?mail|courriel|endere[cç]o(?: para correspond[eê]ncia)?|"
    r"correspond[eê]n(?:cia|ce)|contato|contacto|\b(?:adresse(?: actuelle)?|orcid|fax|"
    r"t[ée]l(?:[ée]phone)?|telefone|fone|cep|cnpj)\b)\s*[:.(–-]?\s*|\S*\s*@|https?://|www\.|"
    r"\b(?:\d{1,4}[,.]?\s*)?(?:rua|avenida|avenue|av\.?|bd\.?|rue|route|boulevard|place|all[ée]e|"
    r"chemin|travessa|caixa postal|B\.?P\.?|b[âa]t\.|C\.? postal|CP|CS|cours|domaine des?)\s+|"
    r"(?<!\w)(?<!UR )(?<!MR )(?<!EA )(?:F[- ]?)?\d{5}(?:-\d{3})?\b|"
    r"\b\d{1,4},\s*(?-i:[A-ZÀ-ÖØ-Þ][a-zà-ÿ]+[-.])|"
    r"\b(?:common address|adresse (?:commune|postale)|code postal|caixa postal|cedex)\b)"
)
ABBR = re.compile(
    r"\b(?:[A-Z]{2,5}\s*[/–-]\s*)?(?:U(?:F[A-Z]{1,6}|E[A-Z]{1,5})|PUC(?:[/\-][A-Z]+)?|"
    r"UNESP|UNICAMP|UNIFESP|USP|UFRGS|UNB|UNISINOS|FURG|CNRS|INRAE?|CIRAD|INRS|IRD|UMR\s*\d{2,5})\b"
)


@dataclass
class Note:
    value: str
    rows: list
    code: str
    people: set
    reason: str


def _surnames(authors):
    result = []
    for author in authors:
        pieces = re.findall(r"[^\W\d_]+", author.get("name", ""), re.UNICODE)
        full = [fold(t) for t in pieces if len(t) > 2]
        if len(full) >= 2 and full[-1] in {"filho", "junior", "neto", "sobrinho", "fils"}:
            full.pop()
        result.append(full[-1] if full else "")
    return result


def _names(s, surnames):
    tokens = {fold(v) for v in re.findall(r"[^\W\d_]+", s)}
    return {n for n, surname in enumerate(surnames) if surname and surname in tokens}


def _org(s):
    # Use case-sensitive acronyms. Many common French function words also spell one.
    return ORG.search(s)


# An OCR paragraph can group numbered appointments, biographies and abstracts.
SEPARATE = re.compile(
    r"\s+(?=(?:\(\*{1,9}\)|\*{1,9}|[1-9]\d?|[IVX]{1,5}|[a-h][.)])\s*[-–.]?\s*"
    r"(?:[Pp]rof|[Mm]estr|[Dd]out|[Gg]rad|[Uu]niversi|[Ii]nstitut|[Ll]aborat|[Dd][ée]part|"
    r"[Ff]aculd|Centro |Station |[Pp]rograma|[Bb]olsista|[Aa]lun|[Ee]nfer|[Mm][ée]dic|"
    r"[Rr]esidente|[Pp]esquis|[Ee]ngen|[Gg]rupo|[Ee]scola|Hospital|[Aa]ssistent|"
    r"Pontif|[Ss]ecretaria|UMR |EA |INRA|CNR|CHU|BASF|UR |U[FES][A-Z]|PUC|I\.N\.R\.A))"
)
NARRATIVE = re.compile(
    r"(?i)\b(?:que|qui|quand|nous|mais|onde|como|entre|foram|são (?!(?-i:[A-ZÀ-Ý]))|"
    r"foi|para que|desenvolveu|exerce|il est|dans le (?!sol)|est le|dans la|na qual|"
    r"constitue\w*|assim|neste|estudo|portanto|demonstra|tem como|sont|cette|leurs|cet|"
    r"publié|intitul[ée]|son (?:article|livre)|publication|données|reçu le|reçue le|"
    r"première (?:fois|partie)|était|ont été|a été|édition|il s['’]agit|artigo|"
    r"livro|recebido|autores|recebida|agradecem|remercie\w*|disponível|examinateur|"
    r"codirect[rui]\w*|rapporteur|jury|video youtube|établissements scolaires|"
    r"niacin|s.a?musera|demande de|elaborado|demonstrou|identifi[éc]\w*|"
    r"de la Gestapo|les donn[ée]es|de plus|comit[ée] (?:de lecture|éditorial)|"
    r"commémorent|osait|tratamento de pacientes|[àa] titre de|travaux pratiques|"
    r"as políticas|of the study|of patients|this paper|hospital (?:use|in|environment)|"
    r"para os|how their|more than|non seulement|un mois|des jeunes|développent)\b"
)
CITED = re.compile(
    r"(?i)(?:\b(?:(?:18|19)\d{2}|20[0-3]\d)[abc]?\b|\bet al\b|https?://|(?:cf\.|eds?\.|vol\.)\s*\d|"
    r"examinateur|rapporteur|soutenu\w*|membres du jury|directeur de thèse|\bISBN\b|\bISSN\b)"
)


def _trim(text):
    text = re.split(
        r"(?i)\s+(?:\(?r[ée]sum[ée]|resumo|abstract|keywords?|palavras[- ]chave|recebid[oa]\b|"
        r"aceit[oa]\b|introdu[cç][aã]o|mots?[- ]cl[ée]s?|[Aa]utor(?:a)? para correspond[eê]ncia|"
        r"\(?re[çc]u le|[àa] para[iî]tre|accepted |submitted |(?:[Ss]ource|[Ff]onte)\s*:|"
        r"trabalho (?:realizado|desenvolvido)|la note d’analyse est|(?:fonte|apoiado)[: ])",
        text,
    )[0]
    text = CONTACT.split(text, maxsplit=1)[0].strip(" (*$|,–:;-")
    text = re.split(
        r"(?<![Uu]niv)(?<=[a-zà-ÿ\)\d])\.\s+(?=[A-ZÀ-Ý0-9])|(?<=[A-Z][A-Z])\.\s+(?=[A-ZÀ-Ý][a-zà-ÿ])|"
        r";\s*(?=[*0-9]|[A-Z][a-z])|,?\s+(?:e |ou )?(?:professor[a]?|doutor[a]?|"
        r"professeur|graduad[oa]|mestre|mestrando|pesquisador[a]?|bolsista|orientador[a]?)\b",
        text,
        maxsplit=1,
    )[0]
    text = re.split(
        r"(?i),?\s+(?:e |et )?(?:professeure?|professor[a]?|doutorand[oa]|"
        r"graduad[oa]|mestre|mestrand[oa]|pesquisador[a]?|bolsista|orientador[a]?)\b",
        text,
    )[0]
    text = re.split(
        r"(?i)\s+(?:e orientand[oa]\b|(?:e )?agrade[cç]\w*\b|"
        r"com (?:o )?apoio (?:financeiro|d[ao])|\((?:19|20)\d\d(?:-\d{2,4})?\)|"
        r"(?:e )?pesquisador(?:a|es)?\b|sob a supervisão|©|ce document a été|"
        r"\*+[A-Z]|(?:recebid[oa]|accepted|received)\s*[:.])",
        text,
    )[0]
    text = re.split(
        r"\.\s*-\s+|\s+[0-9]{1,2}\s*-\s*[a-z]|,\s+(?:da qual|do qual|elle |il est)\b|"
        r"\s+(?:Duas variedades|Ficam frequ|Ficam freqü|[A-Z] autora? |O presente )|\.\.\s+",
        text,
    )[0]
    text = re.split(
        r"\s+(?:Este trabalho|Este artigo|O extraordinário|As Políticas|De acordo com|"
        r"Neste (?:estudo|artigo)|O objetivo|A presente|Autor(?:a)? correspondente|"
        r"Este estudo|Considerando |Uma das|[Ll]e fonctionnement|La présente|"
        r"R[ée]sum[ée]|RESUMO|L.objectif|The (?:present|aim|purpose)|"
        r"Os resultados|E-mail|Recebido |Atualmente |Ficam freq|"
        r"O trabalho|Este texto|R[eé]f[eé]rences\b|Résumé de l’article|"
        r"sous la direction|sob orienta[cç][ãa]o|e sua atua[cç][ãa]o|"
        r"e desenvolve|desenvolve pesquisas|;\s*em fase|Editor |editor[ae]? )",
        text,
    )[0]
    text = re.split(r"[,;]\s*(?:c(?:19|20)\d\d|desenvolve pesquisas|Editor |editor |acesso)\b", text)[0]
    text = re.split(
        r"(?i)\s+(?:au moment de|de haut en bas|[;,]\s*pr[ée]pare |"
        r"em parceria com|sob a orienta[cç][aã]o |en littérature |en charge |"
        r"les plaines |o autor é|ou les universités|e (?:doutor|diretor)|"
        r"ce(?:s|tte) (?:derni(?:ers|ères)|[ée]tude)|\*?Le contenu de cette|[ée]diteur)\b",
        text,
    )[0]
    text = re.split(
        r"(?i)(?<=\w)\.\*\s+(?=[A-ZÀ-Ý])|\s*(?:,|;)\s*"
        r"(?:v\.\s*\d|t\.\s*[IVX\d]|n\.\s*\d|pr[ée]pare une )",
        text,
    )[0]
    text = text.rstrip(" *|,;:.–-/(_")
    if ")" in text and text.count(")") > text.count("("):
        text = text.split(")", 1)[0] if "(" not in text else text.rstrip(")")
    if text.count("(") > text.count(")"):
        text = text.rsplit("(", 1)[0]
    return text.rstrip(" *|,;:.–-/")


def _extract_unit(text):
    """Keep the institution as written, excluding contact details and manuscript dates."""
    raw = tidy(text)
    mark = MARK.match(raw)
    if mark:
        raw = raw[mark.end() :]
    m = _org(raw)
    if not m or m.start() > 195 or STOP.match(raw) or len(raw) < 3:
        return ""
    before = raw[: m.start()]
    if (
        "@" in before
        or REJECT.search(raw[: m.end()])
        or CITED.search(before)
        or re.search(
            r"(?i)\b(?:pu[bv]licad[oa]|realizad[oa]|financiad[oa]|apresentad[oa]|"
            r"resultado|pesquisa realizada|projeto|tese|disserta[çc][aã]o|soutenu\w*|"
            r"financement|remercions|traduit|pseudonyme|inédit|thèse|colloque|congrès|"
            r"veuillez|selon|données|de acordo|cit[ée]|presses|tiré de|notice)\b",
            before,
        )
    ):
        return ""
    start = m.start()
    # A proper noun may precede the generic name in English and in French.
    if fold(m[0]) in {"university", "institute", "collegeof", "researchinstitute"} or (
        fold(m[0]) == "universite"
        and re.search(r"(?:^|[;,] )[\w-]+ (?:Université|UNIVERSITÉ)(?:$| [^\s]*@)", raw)
    ):
        pre = re.search(
            r"(?:^|[,:;()]\s*|\b(?:da|de|du|at|pela|pelo|na|do)\s+)"
            r"((?:(?:[A-ZÀ-ÖØ-Þ][\w'’\-]+)\s+){1,5})$",
            before,
        )
        if pre and not ROLE.search(pre[1]):
            start = pre.start(1)
    value = _trim(raw[start:])
    if len(value) > 230:
        value = re.split(r"[;.]|,\s+[A-Z]{2,}\b", value, maxsplit=1)[0].strip()
    if (
        not value
        or len(value) > 250
        or len(fold(value)) < 3
        or re.search(r"(?i)\S*@|[<>$|]|�|\.(?:br|fr|com|org|edu|net)(?:\b|$)|\b[A-Za-z]+_[a-z]+", value)
        or REJECT.search(value)
        or NARRATIVE.search(value)
        or CITED.search(value)
    ):
        return ""
    if fold(value) in {
        "cnpq",
        "university",
        "universite",
        "universites",
        "faculdade",
        "instituto",
        "centrode",
        "universidade",
        "laboratoire",
        "laboratorio",
        "departement",
        "unidade",
        "musee",
        "museu",
        "institut",
        "hospital",
        "escola",
        "ecole",
    }:
        return ""
    if re.search(
        r"(?i)(?:^laboratoire,|^hospital (?:público|privado|geral e)|"
        r"^unité de (?:volume|temps|longueur|mesure)|^equipe de an[áa]lise|"
        r"^funda[çc][ãa]o de amparo [àa] pesquisa|^INSEE\s*\d{3,}|^photo |"
        r"^universit[ée] de soffie\b|^universit[ée]\s*\([ée]cole doctorale|"
        r"^instituição de ensino|^universidade pública\b|!$|\[acesso\b|"
        r"^university[\"”]|^universit[ée]s\b[.,]|^direction de (?!la\b|l['’]|recherches?)|"
        r"^école publique\b|^musée et |^ONF contient|^service des forestiers|"
        r"^IFRS|^IFOP|^EHESS par |^U[A-Z]+ SUR |[;:] ?c?20\d\d\b|"
        r"^universidade e |^escola tamb[ée]m|^grupo de pesquisa e a |^servi[cç]o de v[áa]rios|"
        r"\b(?:in|vez|the|em|na|no|se|on|mas)$|^laboratory techni|^servi[çc]o de \w{2,} e )",
        value,
    ):
        return ""
    if len(fold(value)) <= 10 and not (
        ABBR.fullmatch(value)
        or value.isupper()
        or value.split()[0].isupper()
        or _org(value)
        and (len(value) < 8 or value.split("/")[0].isupper() or re.fullmatch(r"\w+[- ][A-Z]\w+", value))
    ):
        return ""
    if re.search(
        r"(?i)(?:\b(?:de|d[oa]s?|du|des|et|e|em|pela|da|no|na|le|la|"
        r"departamento|faculdade|federal|instituto|universidade)|d['’])$",
        value,
    ):
        return ""
    return value


def _raw_groups(a, p):
    """Rejoin affiliation lines split across blocks within a single printed column."""
    rows = a.lines(p)
    for j, l in enumerate(rows):
        text = tidy(l.text)
        mark = MARK.match(text)
        if not (_org(text) or ROLE.search(text) or mark or "@" in text):
            continue
        group = [l]
        for t in rows[j + 1 : j + 7]:
            prev = group[-1]
            if (
                t.y < prev.y + 2
                or t.y > prev.bottom + max(4, l.size * 0.7)
                or abs(t.size - l.size) > 1.2
                or abs(t.x - l.x) > 33
                or MARK.match(tidy(t.text))
                or STOP.match(t.text)
                or len(text) > 385
                or prev.text.endswith((".", ";", "!"))
            ):
                break
            if _org(t.text) and not (_org(text) or ROLE.search(text) or mark):
                break
            group.append(t)
            if text.endswith("-") and t.text[:1].islower():
                text = text[:-1] + t.text
            else:
                text += " " + t.text
        yield group, text


def _parts(original):
    # Work from the marked source text. Stripping markup first would lose repeated
    # stars and the distinction between a superscript and an ordinary numeral.
    original = re.sub(r"\*<sup>(\d+)</sup>", r"\1 ", original)
    original = re.sub(r"</(?:tr|td)>", "\n", original, flags=re.IGNORECASE)
    original = re.sub(r"</?[^>]+>|^#+\s*", "", original)
    original = re.sub(r"(?<!\*)\*\*(?=\S)([^\n*]{1,130})\*\*(?=[\s,.]|$)", r"\1", original)
    original = re.sub(
        r"[\w.+-]+@[\w.-]+\.\w+\s*(?=[–—-]?\s*(?:Université|Universidade|est prof|é prof))", " ", original
    )
    original = re.sub(r"\$?\s*\^\s*\{([^}]+)\}\s*\$?", r" \1 ", original)
    for chunk in re.split(
        r"\n+(?=\s*(?:[(*†‡★•+]|[a-h]\s+[A-ZÀ-Ý]|[1-9]\d?[^0-9]|[IVX]{1,5}[. –-]))|"
        r"\s+(?=[(\[]\s*(?:[1-9]\d?|[a-h]|\*{1,9})[\])]\s*[A-ZÀ-Ý])|"
        r"(?i:\n+(?=\s*(?:resumo|abstract|r[ée]sum[ée]|recebid[oa]|reçu le)))",
        original,
    ):
        t = tidy(chunk)
        for part in SEPARATE.split(t):
            if not _org(part):
                continue
            # Mixed author markers may share a single entry, e.g. (a, d) or (1, 3).
            shared = re.match(r"^\(([a-h1-9](?:\s*[,;.]\s*[a-h1-9])+)\)\s+", part)
            if shared:
                for code in re.split(r"\s*[,;.]\s*", shared[1]):
                    yield "(" + code + ") " + part[shared.end() :]
            else:
                yield part


def _blocks(a, page):
    for l in a.ocr_lines(page):
        b = a.ocr(page)["unified"][-l.block - 1]
        kind = b.get("type", "")
        if kind in ("Table", "Figure", "Image", "Reference", "References"):
            continue
        if kind in ("Page-header", "Page-footer") and not (
            ROLE.search(l.text)
            or re.search(r"\w@\w", l.text)
            or MARK.match(l.text)
            and _org(l.text)
            or _org(l.text)
            and re.search(r"(?i)^(?:Laboratoire|Service des calculs|Université)", l.text)
        ):
            continue
        original = b.get("main_text") or l.text
        if not _org(l.text) and not _org(original):
            continue
        for part in _parts(original):
            if len(part) > 1600 and kind == "Footnote":
                part = part[:1600]
            if 3 <= len(part) <= 1600:
                yield [l], part, kind in ("Footnote", "Page-footer", "Page-header")


def _anchor(t, names):
    if len(t) > 148 or STOP.match(t) or CITED.search(t) or REJECT.search(t) or NARRATIVE.search(t):
        return set()
    return _names(t, names)


def _preceding(rows, l, names):
    """Match an isolated name closely above a unit in the same column."""
    for line in reversed(rows):
        if line.y > l.y - 1:
            continue
        if line.bottom < l.y - 48:
            break
        if line.end + 50 < l.x or line.x > l.end + 50:
            continue
        name = _anchor(tidy(line.text), names)
        if name:
            return name
        if len(line.text) > 150 or STOP.match(line.text) or CITED.search(line.text):
            break
    return set()


def _head(a):
    return getattr(a, "article_start", None) or (
        2 if cover(a) and a.count > 1 else (a.title_rows[0].page if a.title_rows else 1)
    )


def _before_person(value, authors):
    """An OCR line may concatenate the following researcher and their unit."""
    if len(value) < 18:
        return value
    for author in authors:
        name = author.get("name", "").strip()
        words = re.findall(r"[^\W\d_]+", name)
        if len(words) < 2 or len("".join(words)) < 6:
            continue
        position = value.lower().find(name.lower())
        if position > 4:
            value = value[:position].rstrip(" .;*–-:,(")
        elif position == 0 and _org(value[len(name) :]):
            value = value[len(name) :].strip(" .,;*–-:(")
    return value


def _bibliographic(t):
    """Reject self-citations as well as author names in bibliographies."""
    return bool(
        re.search(
            r"(?i)\b(?:anais do|in:|th[èe]se de doctorat|tese de doutorado|"
            r"disserta[cç][aã]o\s*\(|pp?\.\s*\d+[-–]\d+|tiré de |"
            r"v\.\s*\d+[,;]|acesso em|revista do|revista de|mem[óo]rias do|"
            r"citation|conference proceedings|actes du |em pauta\s*:|AIP Conference|suppl\)\s*[:\d])",
            t,
        )
        or re.match(r"^(?:\[\d+\]\s*)?[A-ZÀ-Ý'’-]{3,}(?:,|\.)\s+[A-ZÀ-Ý]", t)
        or re.search(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b|\b\d+\s*\(\d+\)\s*[:;,]", t)
    )


def _person_match(text, authors):
    body = fold(text)
    people = set()
    for i, u in enumerate(authors):
        words = [fold(v) for v in re.findall(r"[^\W\d_]+", u["name"]) if len(v) > 2]
        if len(words) < 2:
            continue
        if words[0] in body and (words[-1] in body or len(words) > 2 and words[-2] in body):
            people.add(i)
    return people


def _signed_bio(t, authors):
    return bool(
        _person_match(t[:176], authors)
        and (
            ROLE.search(t[:206])
            or re.search(r"(?i)\b(?:[ée]|est|atua|vinculad[oa]|trabalha|exerce|enseigne)\b", t[:170])
        )
    )


def _body_phrase(t, prefix, direct, signed, foot):
    if (
        _bibliographic(t[:200])
        or re.match(r"^\[\d+\]", t)
        and not foot
        or re.search(r"(?i)^(?:photo\b|clich[ée]\b|dessin\b|pl\.|illustration\b|crédits?)", t)
        or re.search(
            r"(?i)\bc(?:18|19|20)\d\d|\bet al[.,]|éditeurs?|[àa] propos du|"
            r"(?<!\w)doi\b|\bISBN\b|\bISSN\b|"
            r"\bdans l’article|film de|sous la direction de\b",
            prefix,
        )
    ):
        return True
    if re.search(
        r"(?i)\b(?:notre|cette|notamment|ce qui|depois|intitulad[ao]|citado|"
        r"agradec\w*|homenagem|publi[ée]|parue|parution|subven[cç][aã]o)\b",
        prefix,
    ):
        return True
    if not (direct or signed or foot) and len(prefix) > 90:
        return True
    return bool(
        re.match(
            r"(?i)^(?:les |il |la |nos |das |dos |ce |dans |le |para |este |esta |en |que |"
            r"[àa] l[’']exemple|a partir de |as |os |the |this |we |our |au cours )",
            t,
        )
    )


def _fits_unit(unit, title, journal, lang):
    if not unit:
        return False
    core = fold(unit)
    if (
        len(core) >= 13
        and (core[:36] in title or core[:36] in journal)
        or re.search(
            r"(?i)\b(?:par ailleurs|déjà|contribue|s.amusera|permet de|"
            r"bless[eé]\w*|contient l|publicou|essa pesquisa|que se|that the|"
            r"environment|osautores|aussi|font partie|objetivo|de acordo)\b",
            unit,
        )
    ):
        return False
    return not (lang == "fr" and re.match(r"^(?:U[EF][A-Z]{2,}|IF[A-Z]{2,4}|UNIF[A-Z]+)\b", unit))


def _run_in_column(lines, i):
    """Rejoin a narrow signature without mixing lines from another column."""
    line = lines[i]
    yield line
    prev = line
    for l in lines[i + 1 : i + 31]:
        if l.y <= prev.y + 1.5 or abs(l.x - line.x) > 55:
            continue
        if l.y > prev.bottom + max(7, prev.size * 0.9) or abs(l.size - prev.size) > 2.1:
            break
        if (
            STOP.match(l.text)
            or MARK.match(tidy(l.text))
            or re.search(r"\b(?:http|doi|ISBN)\b", l.text, re.IGNORECASE)
        ):
            break
        yield l
        if len(l.text) > 95 or "@" in l.text or re.search(r"[!?]$|(?:[a-zà-ÿ]{3,}|\))\.$", l.text):
            break
        prev = l


def _join_column(group):
    s = ""
    for l in group:
        if s.endswith("-") and l.text[:1].islower():
            s = s[:-1] + l.text
        else:
            s += " " + l.text
    return tidy(s)


def _column_notes(a, meta, names, head, title, journal, markers):
    """Second pass on native columns for signatures, attached notes and sidebar lists."""
    authors = meta.get("authors") or []
    for p in range(head, a.count + 1):
        page = a.pages[p - 1]
        raw_text = " ".join(row[-1] for row in page["lines"])
        bylines = [l for l in a.byline_rows if l.page == p]
        if (
            not bylines
            and p != head
            and not _org(raw_text)
            and not ROLE.search(raw_text)
            and "@" not in raw_text
        ):
            continue
        rows = sorted(a.rows(p), key=lambda l: (round(l.y), l.x))
        signers = [(l, _anchor(l.text, names)) for l in rows if len(l.text) < 95]
        signers = [(l, s) for l, s in signers if s and (len(l.text.split()) < 12 or l in bylines)]
        # A name on the same printed page is not on its own sufficient.
        for i, l in enumerate(rows):
            if (
                l.y < 13
                or len(l.text) < 3
                or l.size > 14.1
                or STOP.match(l.text)
                or not (_org(l.text) or ROLE.search(l.text) or MARK.match(l.text))
            ):
                continue
            prefix = _org(l.text)
            role = ROLE.search(l.text[:90])
            mark = MARK.match(tidy(l.text))
            code = mark[1] if mark else ""
            direct = prefix and prefix.start() <= (mark.end() + 6 if mark else 7)
            # Only a real author note gets to bypass the name-above check.
            marked = bool(
                code
                and (code in markers or code.startswith("*"))
                and (p == head or p in {head + 1, a.count} or role)
            )
            by = [
                s for r, s in signers if -6 <= l.y - r.bottom <= 45 and r.end + 42 > l.x and r.x < l.end + 42
            ]
            if not by and bylines:
                by = [
                    _names(r.text, names)
                    for r in bylines
                    if -8 <= l.y - r.bottom <= 58 and r.end + 60 > l.x and r.x < l.end + 60
                ]
            signed = (by[-1] if by else set()) | _names(l.text[:100], names)
            is_note = role and re.match(
                r"(?i)^(?:[(*†]?\s*)?(?:Prof|Maître|Chercheur|Doctorant|"
                r"Enseignant|Allocataire|Directeur|Ingénieur|Doutor|Mestr)",
                l.text,
            )
            if not (marked or signed or is_note and (p == head or p >= a.count - 1)):
                continue
            if not marked and not direct and not is_note and not (role and signed):
                continue
            if code.isdecimal() and int(code) > len(authors) + 3 and code not in markers:
                continue
            group = list(_run_in_column(rows, i))[:5]
            text = _join_column(group)
            target = _org(text)
            if not target or target.start() > 136:
                continue
            before = text[: target.start()]
            if _body_phrase(text, before, direct, signed, False):
                continue
            if (
                a.language == "pt"
                and not (p == head or bylines or marked or "@" in text)
                and not _signed_bio(text, authors)
                and not any(_person_match(r.text, authors) and -4 <= l.y - r.bottom <= 44 for r, _ in signers)
            ):
                continue
            if not marked and not role and (len(l.text) > 128 or len(before) > 32):
                continue
            if not marked and not is_note and not signed:
                continue
            unit = _before_person(_extract_unit(text), authors)
            if not _fits_unit(unit, title, journal, a.language):
                continue
            yield Note(unit, group, code, signed, "note" if marked else "signature")


def _candidates(a, meta, names, possible=None):
    head = _head(a)
    authors = meta.get("authors") or []
    title = fold((meta.get("title") or {}).get("value") or "")
    journal = fold((meta.get("journal") or {}).get("value") or "")
    markers = {str(m) for u in authors for m in u.get("markers") or []}
    top = a.pages[head - 1]["h"]
    initial = a.lines(head)
    match = [l for l in initial if l.y < top * 0.7 and _anchor(l.text, names)]
    bottom = [min(l.bottom, l.y + 24) for l in a.byline_rows if l.page == head]
    last = max(bottom or [l.bottom for l in match[:3]] or [0])
    first = min([l.y for l in a.byline_rows if l.page == head] or [last])
    stop = min([l.y for l in initial if l.y > max(last - 2, 40) and STOP.match(l.text)] or [top * 0.65])
    for p in range(head, a.count + 1):
        h = a.pages[p - 1]["h"]
        bylines = [r for r in a.byline_rows if r.page == p]
        own_page = p == head or bool(bylines)
        if p > head and bylines:
            first = min(l.y for l in bylines)
            last = max(min(l.bottom, l.y + 24) for l in bylines)
            stop = min([l.y for l in a.lines(p) if l.y > last and STOP.match(l.text)] or [h])
        text = " ".join(row[-1] for row in a.pages[p - 1]["lines"])
        if not own_page and not (
            p >= a.count - 2
            or "@" in text
            or ROLE.search(text)
            or _org(text)
            and (_names(text, names) or p == head + 1)
            or len(a.pages[p - 1]["lines"]) < 9
            or p <= head + 2
        ):
            continue
        raw = []
        if own_page or "@" in text or p >= a.count - 1 or p <= head + 2:
            raw = [(g, t, False) for g, t in _raw_groups(a, p)]
        blocks = list(_blocks(a, p))
        native, ocr = a.lines(p), a.ocr_lines(p)
        for rows, t, foot in [*blocks, *raw]:
            l = rows[0]
            org = _org(t)
            if len(t) < 3 or not org or l.y < 12 or l.y > h * 0.97:
                continue
            is_ocr = l.block < 0
            mark = MARK.match(t)
            code = mark[1] if mark else ""
            if mark and mark.end() >= org.end():
                continue
            prefix = t[mark.end() if mark else 0 : org.start()]
            if "@" in prefix or CITED.search(prefix) or STOP.match(t) or REJECT.search(t[: org.end()]):
                continue
            if not is_ocr and l.size > 13.6 and not code:
                continue
            if title and (fold(t) in title or len(title) > 10 and title in fold(t) and org.start() < 12):
                continue
            role = ROLE.search(prefix)
            contact = bool(re.search(r"\w[\w.+-]*\s*@\s*[\w-]+\.", t[:480]))
            direct = len(prefix.strip(" +-.,(–:")) < 4
            in_name = _names(prefix[:140], names)
            signed = in_name
            if not signed and (direct or role or org.start() < 30):
                signed = _preceding(ocr if is_ocr else native, l, names)
            if _body_phrase(t, prefix, direct, in_name, foot):
                continue
            if (
                code.isdecimal()
                and not own_page
                and (
                    not role
                    and not contact
                    or re.match(r"^\[?\d{1,3}[.\]]\s*[A-ZÀ-Ý][\w'’-]+\s*(?:,|[A-Z]\b)", t)
                )
            ):
                continue
            if code.isdecimal() and int(code) > len(authors) + 3 and not signed and code not in markers:
                continue
            near = own_page and (
                (last and first - 8 <= l.y < min(stop, last + 135)) or not last and l.y < min(stop, h * 0.50)
            )
            # A recognizable unit has to occur at an actual author position.
            # A company in a caption, an author citation, and a funder are not signatures.
            if (
                not direct
                and not role
                and not signed
                and not contact
                and not (code and len(prefix) < 55 or near and len(prefix) < 50 and len(t) < 200)
            ):
                continue
            back_note = (
                not own_page
                and p >= a.count - 2
                and a.language == "pt"
                and code
                and re.fullmatch("[IVX]{1,6}", code)
                and direct
            )
            marked = bool(code and (code in markers or own_page and (foot or role or near)))
            if (
                own_page
                and l.y < first - 23
                and not (signed or marked or foot and (contact or role) or role and len(t) < 145)
            ):
                continue
            reason = None
            if near and (role or direct or signed or code or contact or len(prefix) < 50 and len(t) < 200):
                reason = "byline"
            elif (
                foot
                and code in {"*", "**", "***", "★", "•"}
                and (role or direct)
                and (p <= head + 3 or signed or contact)
                or back_note
                or marked
                and (direct or role or contact or len(prefix) < 70)
                and (own_page or role or contact or code in markers and not code.isdecimal())
                or own_page
                and (foot or l.y > h * 0.60)
                and (
                    role
                    and (foot or role.start() <= 14 or in_name)
                    or direct
                    and foot
                    or contact
                    and (direct or len(prefix) < 70)
                )
            ):
                reason = "note"
            elif (
                role
                and role.start() < 6
                and len(t) < 215
                and (own_page or p >= a.count - 1)
                or signed
                and (role or contact or org.start() < 115)
                and len(t) < 545
            ):
                reason = "signature"
            elif (
                contact
                and (direct or role or org.start() < 50)
                and (len(t) < 560 or foot and direct)
                and (own_page or role or direct or foot)
            ):
                reason = "contact"
            if not reason:
                continue
            if (
                reason in ("signature", "contact")
                and not (contact or role)
                and (
                    len(t) > 265
                    or t.count(",") > 9
                    or CITED.search(t[:120])
                    or re.search(r"(?i)\b(?:par|selon|dans|pour|voir|p\.|in:|pp\.)\b", prefix)
                )
            ):
                continue
            if not near and not (marked or contact or signed or role or back_note or foot):
                continue
            if (
                reason == "signature"
                and not (in_name or marked or contact)
                and role
                and not signed
                and not (a.language == "fr" and role.start() < 13 and (p <= head + 1 or p >= a.count - 1))
            ):
                continue
            if (
                not own_page
                and a.language == "pt"
                and not (back_note or contact or marked)
                and not _signed_bio(t, authors)
            ):
                # The surname alone may come from a cited author or from the article topic.
                # In Portuguese biographies require the first and last names, or an
                # isolated appointment directly below the complete signature.
                neighborhood = ocr if is_ocr else native
                if not (
                    signed
                    and (role or direct)
                    and any(
                        -3 <= l.y - r.bottom <= 38
                        and len(r.text) <= 106
                        and _person_match(r.text, authors)
                        and not _bibliographic(r.text)
                        for r in neighborhood
                    )
                ):
                    continue
            if signed and not in_name and not (direct or role or code or contact):
                continue
            if not (near or marked or back_note or in_name or foot or contact) and len(t) > 148:
                continue
            if not own_page and not (role or contact or code or signed or back_note):
                continue
            if (
                not (signed or marked or contact)
                and role
                and re.match(r"(?i)^prof(?:essor|esseure?)?\.\s*(?:Dr\.?\s*)?[A-ZÀ-Ý][a-zà-ÿ]+\s+[A-ZÀ-Ý]", t)
            ):
                continue
            unit = _before_person(_extract_unit(t), authors)
            suffix = re.search(r"(?<=[a-zà-ÿ])([1-9])$", unit)
            if suffix and suffix[1] in markers and not code and a.language == "pt":
                code, unit = suffix[1], unit[: suffix.start()]
            if unit and _fits_unit(unit, title, journal, a.language):
                yield Note(unit, rows, code, signed, reason)
            elif (
                possible is not None
                and (in_name or marked or contact or near and direct or foot and role)
                and not (REJECT.search(t) or CITED.search(t[: org.start()]) or STOP.match(t) or len(t) > 620)
            ):
                possible.append((p, t[:150]))


def _same_place(x, y):
    a, b = x.rows[0], y.rows[0]
    return (
        a.page == b.page
        and max(a.y, b.y) < min(x.rows[-1].bottom, y.rows[-1].bottom) + 2
        and a.x <= b.end + 8
        and b.x <= a.end + 8
    )


def _distinct(items):
    """Use a single representation of each printed note and keep all distinct markers."""
    chosen = []
    for note in items:
        k = fold(note.value)
        for other in chosen:
            v = fold(other.value)
            near = _same_place(note, other)
            # Two separately marked authors can share the same institution.
            if (
                note.code
                and other.code
                and note.code != other.code
                and not (near and note.rows[0].block >= 0 > other.rows[0].block and k in v)
            ):
                continue
            if v == k:
                if note.code and not other.code:
                    other.code = note.code
                if not note.code or note.code == other.code:
                    other.people.update(note.people)
                break
            if not near:
                continue
            is_copy = note.rows[0].block >= 0 > other.rows[0].block
            if k in v or (is_copy and k[:17] == v[:17] and len(k) >= 17):
                break
            if is_copy and note.code == other.code and note.code and k[:4] == v[:4]:
                break
            if v in k and (not is_copy or k.index(v) < 12) and len(v) >= 14:
                other.value, other.rows = note.value, note.rows
                break
        else:
            chosen.append(note)
    return chosen


def _link(authors, notes):
    """Tie a unit to an author only using matching markers, a signature, or a shared byline."""
    distinct = list(dict.fromkeys(q.value for q in notes))
    coded = {q.code for q in notes if q.code}
    marked = any(u.get("markers") for u in authors)
    for i, u in enumerate(authors):
        marks = [str(t) for t in (u.get("markers") or [])]
        options = [q for q in notes if q.reason == "signed_unit" and i in q.people]
        if not options:
            options = [q for m in marks for q in notes if m == q.code]
        if not options:
            options = [
                q for q in notes if i in q.people and len(q.people) == 1 and (not q.code or not marked)
            ]
        if not options and len(authors) == 1:
            options = notes
        if not options and not marks and len([q for q in notes if not q.code]) == 1:
            common = next(q for q in notes if not q.code)
            if common.reason == "byline" and (not common.people or i in common.people):
                options = [common]
        if not options and len(distinct) == 1 and not (set(marks) - coded):
            q = notes[0]
            plural = any(
                re.search(
                    r"(?i)\b(?:autores|professores|mestrandos|graduand[oa]s|"
                    r"acad[eê]micos|pesquisadores|alunos|les auteurs)\b",
                    r.text,
                )
                for r in q.rows
            )
            if (not coded and q.reason == "byline" and len(q.people) != 1) or plural:
                options = notes
        u["affiliation"] = options[0].value if options else None
    return distinct


def _review_unit(a, page, quote):
    """Keep ambiguous text available without promoting an address or a former role."""
    clue = fold(quote)
    for row in a.ocr_lines(page) + a.lines(page):
        key = fold(row.text)
        if clue and len(key) >= 9 and (clue in key or key in clue):
            a.evidence["possible_affiliation"] = {
                **a.location(row),
                "quote": quote,
                "rule": f"{a.language}_unconfirmed_unit",
            }
            break
    if re.search(r"(?i)\b(?:ancien|ancienne)\s+(?:directeur|directrice|président)", quote):
        reason = "作者简介列出曾任职务，无法确认发表时的所属机构。"
    elif re.search(r"(?i)\b(?:honoraire|émérite|retraité)\b", quote):
        reason = "署名仅见荣誉或退休职衔及联系方式，所属机构待核。"
    elif re.search(r"(?i)\b(?:ingénieur|ministre|professeur)\b", quote):
        reason = "署名所列职衔和地址不足以确认所属机构。"
    elif re.search(r"\b\d{5}\b", quote) and ("@" in quote or "mail" in quote.lower()):
        reason = "署名注列出联系地址，尚不能确认其中的名称是作者所属机构。"
    else:
        reason = "有疑似机构文字，尚未确认与署名的关系。"
    return f"第 {page} 页{reason}"


def _no_unit(a, meta, possible, names):
    """A missing appointment is a negative finding only after checking both text layers."""
    head = _head(a)
    pages = {head, a.count}
    readable = False
    for p in range(head, a.count + 1):
        for lines in (a.ocr_lines(p), a.lines(p)):
            if p == head and sum(len(t.text) for t in lines) >= 110:
                readable = True
            for l in lines:
                if len(l.text) > 520 or len(l.text) < 4:
                    continue
                text = tidy(l.text)
                author_note = bool(MARK.match(text) and ROLE.search(text[:120]))
                if not (
                    author_note
                    or "@" in text
                    or p == head
                    or (ROLE.search(text[:110]) and _names(text[:96], names))
                ):
                    continue
                if author_note or "@" in text:
                    pages.add(p)
                m = _org(text)
                if not m or "@" in text[: m.start()] or m.start() > 170 or STOP.match(text):
                    continue
                if REJECT.search(text) or CITED.search(text[: m.start()]):
                    continue
                if (
                    author_note
                    or ("@" in text and ROLE.search(text[: m.start()]))
                    or (_names(text[: m.start()], names) and len(text) < 170)
                ):
                    possible.append((p, text[:130]))
    exclusions = []
    if a.language == "fr" and possible:
        from .french_units import review_possible

        possible = review_possible(meta, possible, a)
        exclusions = list(getattr(possible, "excluded", ()))
        pages.update(p for p, _ in exclusions)
    elif a.language == "pt" and possible:
        from .portuguese_units import review_possible

        possible, exclusions = review_possible(meta, possible)
        pages.update(p for p, _ in exclusions)
    key = a.language + "_"
    if "study_site" in a.evidence:
        a.clear(meta, "affiliations", key + "unresolved_study_site")
        a.flags["affiliations"] = (
            f"第 {a.evidence['study_site']['page']} 页列有研究开展单位，尚不能确认是作者署名单位。"
        )
        return
    if not readable or possible:
        a.clear(meta, "affiliations", key + "unresolved_affiliation")
        a.flags["affiliations"] = (
            _review_unit(a, possible[0][0], possible[0][1])
            if possible
            else "署名页可读文字不足，无法确认作者机构。"
        )
        return
    reason = f"已核对第 {head} 页署名、文内作者注及篇末署名，原文未列作者所属机构。"
    if "authors" in a.absences:
        reason = "正文未列作者署名，作者注和篇末也没有列出作者所属机构。"
    elif a.language == "pt" and re.search(r"(?im)\bdepoimentos\s+sobre\b", a.full[:800]) and re.search(
        r"(?i)\bEditor Científico Responsável\b", a.full[:1300]
    ) and re.search(r"(?i)\bUniversidade\b", a.full):
        reason = f"第 {head} 页署名为责任编辑，未列其所属机构。来函中的单位属于来函者。"
    elif len(pages) > 2 or any(u.get("markers") for u in meta.get("authors") or []):
        reason = f"已核对第 {head} 页署名、上标、联系方式及篇末作者注，未列可归属的作者机构。"
    if exclusions:
        reason += " " + " ".join(dict.fromkeys(f"第 {p} 页{why}" for p, why in exclusions))
    a.absent(meta, "affiliations", reason, key + "no_printed_affiliation", sorted(pages))


def apply(a, meta):
    from .scope import article_pages

    with article_pages(a):
        _apply(a, meta)


def _apply(a, meta):
    from .links import connect
    from .signatures import recover

    authors = meta.get("authors") or []
    possible = []
    names = _surnames(authors)
    notes = _distinct(_candidates(a, meta, names, possible))
    if authors and (not notes or any(not u.get("affiliation") for u in authors)):
        title = fold((meta.get("title") or {}).get("value") or "")
        journal = fold((meta.get("journal") or {}).get("value") or "")
        markers = {m for u in authors for m in u.get("markers") or []}
        missing = markers - {q.code for q in notes}
        if not notes or missing:
            extra = _column_notes(a, meta, names, _head(a), title, journal, markers)
            supplements = [q for q in extra if not notes or (q.code and q.code in missing)]
            notes = _distinct([*notes, *supplements])
    if authors and not notes:
        notes = _distinct(recover(a, meta))
    if authors and a.language == "fr":
        from .french_units import refine

        notes = _distinct(refine(a, meta, notes, possible))
    if authors and a.language == "pt":
        from .portuguese_units import refine

        notes = _distinct(refine(a, meta, notes, possible, _head(a)))
    if not authors and "authors" in a.absences:
        notes = []
        possible = []
    values = _link(authors, notes)
    if notes:
        linked = connect(a, authors, notes)
        proof = [l for note in notes for l in note.rows]
        a.set(meta, "affiliations", values, proof, a.language + "_appointments")
        a.evidence["affiliations"]["notes"] = [
            dict(
                a.location(note.rows),
                text=note.value,
                marker=note.code,
                rule=note.reason,
                quote=" ".join(l.text for l in note.rows)[:420],
            )
            for note in notes
        ]
        if linked:
            a.evidence["affiliations"]["links"] = {str(i): why for i, why in linked.items()}
        unlinked = [u for u in authors if not u.get("affiliation")]
        if unlinked:
            a.flags["author_affiliation"] = f"保留原文机构，有 {len(unlinked)} 位署名尚未能与具体机构对应。"
        return
    _no_unit(a, meta, possible, names)
