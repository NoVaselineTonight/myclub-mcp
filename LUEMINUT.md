# myclub-mcp

Tämän avulla Claude voi lukea myClub-tapahtumasi ja merkitä sinut osallistuvaksi tai poissa olevaksi.

Ohjelma toimii omalla koneellasi ja kirjautuu seurasi myClub-sivulle sinun tunnuksillasi. Se ei ole myClubin virallinen työkalu: se lukee samoja sivuja kuin sinä selaimessa, joten se voi lakata toimimasta, jos myClub muuttaa sivujaan.

## Mitä Claudelta voi kysyä

- "Mitä tapahtumia minulla on myClubissa ensi viikolla?"
- "Ketkä ovat tulossa tiistain treeneihin?"
- "Merkitse minut osallistuvaksi kaikkiin LePy tytöt 2014 -tiistaitreeneihin jouluun asti."
- "Merkitse minut poissa olevaksi perjantaina, syy: matkoilla."
- "Mihin joulukuun tapahtumiin en ole vielä vastannut?"
- "Merkitse lapseni kaikkiin ensi viikon treeneihin." (kun samalla tunnuksella on myös lapsesi)

## Mitä se tekee ja mitä ei

| | |
|---|---|
| Lukee tulevat tapahtumasi | Kyllä, koko kauden ajalta |
| Näyttää osallistujat, poissaolijat ja vastaamattomat | Kyllä, omista tapahtumistasi, siltä osin kuin myClub näyttää ne sinulle |
| Merkitsee **sinut** (tai samalla tunnuksella olevan lapsesi) osallistuvaksi tai poissa olevaksi, tai poistaa vastauksen | Kyllä, mutta näyttää ensin listan ja kysyy luvan |
| Maksulliset tapahtumat | Vain jos hyväksyt erikseen juuri sen hinnan |
| Ilmoittautumiset, joissa on rajattu määrä paikkoja | Ei. Ilmoittaudu myClubissa |
| Menneet tapahtumat | Ei. myClub näyttää jäsenille vain tulevat tapahtumat |
| Oman tunnuksesi ulkopuolisten merkitseminen, tapahtumien muokkaus, viestit, hallintanäkymä | Ei. Ohjelma estää nämä pyynnöt |
| Tunnus, jolla on useita jäseniä (vanhempi ja lapset) | Kyllä. Kerro, kenen tapahtumista on kyse ("minä" tai lapsen nimi). Jos et kerro, Claude kysyy. Katso [sivun loppu](#yksi-tunnus-monta-jäsentä) |

## Tietosuoja: mitä tekoäly näkee

Ohjelma toimii omalla koneellasi. Kun kysyt Claudelta jotain, Claude kysyy ohjelmalta, ja Claudelle annetaan vain nämä tiedot:

| myClubista | Claudelle annetaan |
|---|---|
| Omat tulevat tapahtumasi | Nimi, päivä ja kellonaika, ryhmä, paikka, tapahtumatyyppi, osallistujamäärä, oma vastauksesi, hinta, vapaat paikat |
| Omien tapahtumiesi osallistujalistat | **Jokaisesta henkilöstä nimi ja rooli (pelaaja, valmentaja, ...). Ei mitään muuta.** |
| Oman tunnuksesi jäsenet (sinä ja lapsesi) | Heidän nimensä |

**Pelaajista tai muista henkilöistä ei anneta tekoälylle mitään muita henkilötietoja.** Ei puhelinnumeroita, sähköpostiosoitteita, kotiosoitteita, syntymäaikoja, huoltajien tietoja, kuvia, pelinumeroita, jäsennumeroita, terveystietoja, laskuja eikä viestejä.

Näin se varmistetaan:

- Ohjelma voi avata vain kolmenlaisia sivuja: tapahtumalistasi, niiden tapahtumien tiedot ja omien tapahtumiesi osallistujalistat. Jäsenprofiileja, yhteystietoja, laskuja ja viestejä se ei voi avata: ohjelma estää nämä pyynnöt ennen kuin ne lähtevät.
- myClubin osallistujasivulla on jokaisesta henkilöstä myös jäsennumero, kuva, pelinumero ja linkki yhteystietoihin. Ohjelma jättää ne pois ja välittää vain nimen ja roolin. Testi `tests/test_privacy.py` varmistaa tämän.
- Salasanaasi ei näytetä Claudelle. Se kirjoitetaan asennusohjelman omaan ikkunaan ja pysyy omalla koneellasi.
- Ohjelmalla ei ole omaa palvelinta eikä se kerää tilastoja. Se on yhteydessä vain seurasi myClub-sivuun.

Hyvä tietää: nimet, joista kysyt, tulevat osaksi keskusteluasi Clauden kanssa, samoin kuin kaikki muukin, mitä sinne kirjoitat. Jos merkitset itsesi poissa olevaksi ja annat syyn, syy menee tapahtuman järjestäjille myClubin kautta, aivan kuten sivulla kirjoitettuna.

## Asennus

Tarvitset ensin kaksi asiaa:

- [Claude-työpöytäsovellus](https://claude.ai/download), asennettuna ja kerran avattuna.
- [Python](https://www.python.org/downloads/), versio 3.11 tai uudempi. Windowsissa rastita asennusohjelman ensimmäisellä sivulla **Add python.exe to PATH**.

Liitä sitten yksi rivi komentoikkunaan.

**Windows**: avaa PowerShell (paina Windows-näppäintä, kirjoita `PowerShell` ja paina Enter) ja liitä:

```powershell
irm https://raw.githubusercontent.com/NoVaselineTonight/myclub-mcp/main/install.ps1 | iex
```

**macOS tai Linux**: avaa Pääte (Terminal) ja liitä:

```sh
sh -c "$(curl -fsSL https://raw.githubusercontent.com/NoVaselineTonight/myclub-mcp/main/install.sh)"
```

Komento lataa uusimman version ja asentaa sen. Sen jälkeen:

1. **Vastaa kysymyksiin**: seuran nimi (osa ennen `.myclub.fi`, esimerkiksi `lepy`), myClub-sähköpostisi ja salasanasi sekä se, pysytkö kirjautuneena.
2. **Käynnistä Claude uudelleen**: sulje se kokonaan (Windowsissa myös kellon vieressä olevasta kuvakkeesta) ja avaa uudelleen.
3. **Kokeile**: kysy Claudelta "Mitä tapahtumia minulla on myClubissa ensi viikolla?"

Kun haluat päivittää ohjelman, liitä sama rivi uudelleen.

### Ilman komentoikkunaa

1. **Lataa** [myclub-mcp.zip](https://github.com/NoVaselineTonight/myclub-mcp/releases/latest/download/myclub-mcp.zip).
2. **Pura zip**: napsauta sitä hiiren oikealla ja valitse **Pura kaikki**. Asennus ei toimi suoraan zipin sisältä.
3. **Käynnistä asennus** puretusta kansiosta.
   - Windows: kaksoisnapsauta `install.cmd`. Jos Windows näyttää ilmoituksen "Windows suojasi tietokonettasi", valitse **Lisätietoja** ja sitten **Suorita joka tapauksessa**.
   - macOS: avaa Pääte (Terminal), kirjoita `sh ` (ja välilyönti), vedä `install.sh` ikkunaan ja paina Enter.

Jatka sitten yllä olevista kolmesta kohdasta.

Salasanasi tallentuu vain omalle koneellesi (Windowsissa tunnistetietojen hallintaan, macOS:ssä avainnippuun), ja vain jos valitset pysyväsi kirjautuneena.

## Uudelleen kirjautuminen, uloskirjautuminen ja poistaminen

Windowsissa asennus jättää kolme pikakuvaketta kansioon `%LOCALAPPDATA%\myclub-mcp` (liitä se Resurssienhallinnan osoiteriville). Kaksoisnapsauta tarvitsemaasi:

| Tiedosto | Mitä se tekee |
|---|---|
| `login.cmd` | Kirjautuu uudelleen, esimerkiksi kun olet vaihtanut myClub-salasanasi tai kun toinen perheenjäsen haluaa käyttää ohjelmaa. |
| `logout.cmd` | Poistaa tallennetun salasanan ja istunnon. Claude ei voi lukea myClubiasi ennen kuin kirjaudut uudelleen. |
| `uninstall.cmd` | Kirjaa ulos, poistaa työkalun Claudesta ja poistaa tallennetun seuran nimen ja sähköpostin. Poista lopuksi itse kansio. |

macOS:ssä sama tehdään Päätteessä: `~/.local/share/myclub-mcp/venv/bin/python -m myclub_mcp login` (tai `logout` tai `connect --remove`).

## Turvallisuus

- Ohjelma voi lähettää myClubiin vain ennalta sallittuja pyyntöjä: kirjautumisen, omien tapahtumiesi lukemisen, oman osallistumisesi muutoksen ja vaihdon oman tunnuksesi jäseneen, jonka olet nimennyt. Kaikki muu estetään.
- Jos tunnuksella on useita jäseniä, mitään ei lueta eikä muuteta ennen kuin jäsen on nimetty. Yhdelle jäsenelle näytettyä muutoslistaa ei voi hyväksyä toisen nimissä.
- Mitään ei muuteta ennen kuin olet nähnyt listan muutoksista ja hyväksynyt sen.
- Jokaisen muutoksen jälkeen ohjelma tarkistaa myClubista, että muutos näkyy siellä.

## Yksi tunnus, monta jäsentä

Vanhemman myClub-tunnuksella on usein myös lapset. Ohjelma toimii silloin yhden jäsenen nimissä kerrallaan, sen jonka nimeät: "mitä Liisalla on ensi viikolla?", "merkitse minut tiistaille". Jos ei ole selvää, ketä tarkoitat, Claude kysyy eikä arvaa, ja jokaisessa vastauksessa kerrotaan, kenen tapahtumista on kyse.

Jäsen vaihdetaan samalla tavalla kuin myClubin oikean yläkulman valikosta, ja sen jälkeen ohjelma tarkistaa sivulta, että myClub todella vaihtoi jäsenen, ennen kuin se lukee tai muuttaa mitään. Jos tätä ei voi varmistaa, ohjelma pysähtyy ja kertoo siitä.

Tämä osa on uusi versiossa 0.2, ja sitä on toistaiseksi testattu vain myClubia jäljittelevällä testisivulla, ei oikealla perhetunnuksella. Jos ohjelma pysähtyy sinun tunnuksellasi ilmoitukseen, mitään ei muutettu; [kerro siitä](https://github.com/NoVaselineTonight/myclub-mcp/issues).
