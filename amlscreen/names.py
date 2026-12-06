"""Given names that are the same name in another language, or a common nickname.

Sanctions lists mix languages: the same person may be listed as Mikhail, searched as Michael, Miguel or
Mike. The groups below are curated, small and readable on purpose: an analyst can read them and say whether
a group is wrong for their market. Matching on a group is reported as NAME_EQUIVALENT and scores lower
than an exact match; it never decides anything on its own.
"""

GROUPS = [
    "william bill billy will willy wilhelm guillermo guillaume vilhelm wim willem",
    "michael mikhail mihail mikael mikkel miguel michel mike mick mikhael mihkel michail mikael misha",
    "john ivan jan johan johann juan jean giovanni gianni joao ioan ioannis yiannis yannis hans johannes jon jack johnny ivo evan yahya",
    "peter pyotr pjotr petr pedro pierre pietro petros piotr pieter boutros",
    "paul pavel pablo paulo pavlos pol paolo boulos pavol",
    "alexander aleksandr alexandr alexandre alejandro alessandro aleksandar alexandros oleksandr aleksander aliaksandr alyaksandr iskander iskandar sasha sandro alex",
    "george georg georgiy georgi jorge giorgio yuri yuriy jurgen gyorgy girgis jirjis giorgos jerzy egor",
    "joseph yusuf yousef youssef yosef jose giuseppe josef iosif jozef yousuf joe",
    "james jacob yaqub jakob yakov jacques giacomo jaime diego santiago jim jamie yaakov",
    "abraham ibrahim avraham abram ebrahim abraao",
    "solomon sulayman suleiman sulaiman shlomo salomon soliman suleyman",
    "david dawud daud davit dawood dovid",
    "isaac ishaq yitzhak izak",
    "moses musa moshe moise moises mose",
    "mary maryam maria miriam marie mariam",
    "daniel danyal danil daniil",
    "stephen stefan stepan esteban istvan steven stephane stefano stevan",
    "nicholas nikolai nikolay nicolas nicolai niklas nikola nicola miklos nils nikolaos nico nick klaus",
    "andrew andrei andrey andreas andres andre andrzej andrea anders andrij",
    "matthew matvei mattias mateo matteo matthias matthieu matyas mathias",
    "luke luka lucas lukas lucian lukasz",
    "mark marko marc marcus markus marco marcos",
    "thomas tomas tomasz tommaso tuma thoma tom",
    "philip filip philippe felipe filipp phillip pilip",
    "anthony anton antonio antoine antun tony",
    "leo lev leon leone",
    "victor viktor vittorio vicente",
    "vladimir wladimir volodymyr vladimiro vladimír",
    "sergei sergey serhii sergio serge sergej serguei sergiy",
    "dmitri dmitry dmitriy dimitri demetrios dimitrios dmytro dmitrij dimitar dimitry",
    "evgeny yevgeny eugene eugen eugenio evgeniy yevhen yevgeniy evgenii jevgenij eugeniusz",
    "alexey aleksei alexei alexis aleksey oleksiy",
    "muhammad mohammed mohamed mehmet mehmed muhammed mohammad mohamad mahomet muhamed muhd mohd mamadou mohamud",
    "ahmed ahmad ahmet achmed ahmat",
    "hussein husayn hussain huseyin hossein hosein husain",
    "ali aly",
    "omar umar omer umer",
    "abdullah abdallah abdulla abdalla",
    "mustafa mostafa mustapha",
    "ismail ismael ishmael",
    "khalid khaled halid",
    "mahmoud mahmud mahmut",
    "hasan hassan",
    "fatima fatma fatimah",
    "elena helen helena yelena jelena ilona",
    "catherine ekaterina yekaterina katherine katarina caterina catalina katerina",
    "anna ana anne hanna anya",
    "olga olha helga",
    "maria marija",
    "charles karl carl carlos karel carlo charlie",
    "henry heinrich henri enrique enrico hendrik",
    "francis francisco francois franz francesco frank franciszek",
    "robert roberto rupert ruprecht robbie bob",
    "richard ricardo riccardo rikard rick",
    "edward eduard eduardo edoardo",
    "frederick friedrich frederic federico fredrik fred",
    "lawrence laurence lorenzo laurent lars lauri",
    "bartholomew bartolomeo bartosz bartolome",
    "alberto albert albrecht",
    "ernest ernesto ernst",
    "ivan ioan",
    "gabriel jibril jabril",
    "raphael rafael rafail rafa",
    "joshua yeshua yehoshua josue",
    "elijah ilya ilyas eliyahu elias elie",
    "jonathan yonatan jonas",
    "benjamin binyamin",
    "samuel shmuel samuil samouil",
    "adam adem",
    "jason iason",
    "sophia sofia sofiya",
    "alexandra aleksandra alessandra alexandrine",
    "svetlana svitlana",
    "tatiana tatyana tetiana tatjana",
    "baptist battista baptiste batista bautista",
    "natalia natalya nataliya natalija",
]

_GROUP_OF: dict[str, int] = {}
for _i, _g in enumerate(GROUPS):
    for _t in _g.split():
        _GROUP_OF.setdefault(_t, _i)   # a name in two groups keeps its first (more specific) group


def group_of(token: str) -> int | None:
    return _GROUP_OF.get(token)


def members(token: str) -> list[str]:
    g = _GROUP_OF.get(token)
    return GROUPS[g].split() if g is not None else []


def equivalent(a: str, b: str) -> bool:
    ga, gb = _GROUP_OF.get(a), _GROUP_OF.get(b)
    return ga is not None and ga == gb
