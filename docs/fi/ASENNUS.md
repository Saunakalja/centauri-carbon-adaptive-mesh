# Adaptive bed mesh OC 0.3.0:aan – asennus ssh:lla

Vain `/app/app` vaihtuu. Muuta tulostimessa ei muuteta. Korvaa komennoissa
`<IP>` tulostimen IP-osoitteella. Aja jokainen komento erikseen.

## Tiedostot

| Tulostimen nykyinen /app/app (sha256) | Asenna | sha256 asennuksen jälkeen |
| --- | --- | --- |
| `515d4d42…` (alkuperäinen OC 0.3.0) | `app_adaptive` | `cf0a5dfe254174f39acf58a42283abbb5863d0e5cd393164257e5ba252b60c40` |
| `a11b2a3c…` (OC 0.3.0 + valinnainen LED-patch) | `app_adaptive_led` | `d8c821960ac226b133d75b364dfdb550cd4583bb20706b9fed6c3442277b9a50` |

Jos tiiviste on jokin muu, älä jatka. Vaihtoehtoisesti voit tehdä tiedoston itse
omasta `/app/app`-kopiostasi: `python3 adaptive_patch.py app app_adaptive`.

Alla olevat komennot käyttävät nimeä `app_adaptive`. LED-versiossa käytä kaikkialla
nimeä `app_adaptive_led`.

## 1. Tarkista nykyinen sovellus (tulostimella)

```
sha256sum /app/app
```

## 2. Asetustiedostot talteen PC:lle (PC:n komentorivillä)

```
scp -r root@<IP>:/board-resource ./board-resource-varmuuskopio
```

## 3. Nykyinen sovellus talteen (tulostimella)

```
cp -p /app/app /user-resource/app.before_adaptive && sha256sum /user-resource/app.before_adaptive
```

Tiivisteen pitää olla sama kuin kohdassa 1.

## 4. Uusi tiedosto tulostimelle (PC:llä, kansiossa jossa tiedosto on)

```
scp app_adaptive root@<IP>:/user-resource/app_adaptive
```

Jos scp valittaa sftp:stä, lisää `-O` heti `scp`:n perään.

## 5. Tarkista siirretty tiedosto (tulostimella)

```
sha256sum /user-resource/app_adaptive
```

Vertaa taulukkoon.

## 6. Vaihda sovellus (tulostimella)

```
cp /user-resource/app_adaptive /app/app.new && chmod 755 /app/app.new && mv /app/app.new /app/app && sync && sha256sum /app/app
```

```
reboot
```

## 7. Orca

Korvaa aloituskoodin `BED_MESH_CALIBRATE`-rivi tällä:

```
BED_MESH_CALIBRATE METHOD=fast ADAPTIVE=1 MESH_MIN={adaptive_bed_mesh_min[0]},{adaptive_bed_mesh_min[1]} MESH_MAX={adaptive_bed_mesh_max[0]},{adaptive_bed_mesh_max[1]} PROBE_COUNT={bed_mesh_probe_count[0]},{bed_mesh_probe_count[1]}
```

Printer settings → Basic information → Adaptive bed mesh: Bed mesh min 20,20,
Bed mesh max 246,246, Probe point distance 50,50, Mesh margin 10.

Jokaisella suutinkoon printteriprofiililla on oma aloituskoodi ja asetukset, joten
muuta kaikki käyttämäsi profiilit.

## 8. Ensimmäiset testit

1. Tulosta kerran vanhalla aloituskoodilla (ilman ADAPTIVEa). Toiminnan pitää olla
   kuten ennen.
2. Tulosta pieni kappale uudella rivillä. Tulostin mittaa vain kappaleen alueen
   (Orcalla 4×4–6×6 pistettä).
3. Katso lokirivit (tulostimella):

```
grep -a -r "ADAPTIVE" /board-resource/log*
```

Onnistuneessa ajossa rivejä on kolme, esimerkiksi:

```
/board-resource/log2:[bed_mesh][354][Info][1701577]:ADAPTIVE=1 requested X 101.678..138.323 Y 109.677..146.323, 4x4
/board-resource/log2:[bed_mesh][414][Info][1701696]:ADAPTIVE mesh 4x4 X 101.678..138.323 Y 109.677..146.323
/board-resource/log2:[bed_mesh][423][Info][1789243]:ADAPTIVE mesh active (RAM only, profile not saved)
```

Lokitiedoston numero vaihtelee, koska firmware kierrättää lokejaan.

Jos parametreissa on virhe (esim. Orcan paikkamerkki ei korvautunut), tulostin
pysähtyy ennen mittausta samalla tavalla kuin mittausvirheessä. Näytöllä näkyy
silloin ErrorCode 502 ("Leveling sensor data collection error"), mutta todellinen syy
on lokissa rivillä `ADAPTIVE error: …`.

## Valinnainen: valot päälle käynnistyksessä

`app_adaptive_led` sisältää myös LED-patchin, joka sytyttää työkalupään valon (led1) ja
kammiovalon (led2) käynnistyksessä. Se tarvitsee kaksi asetusta tiedostoon
`/board-resource/user_printer.cfg`. Tarkista ensin, ettei tiedostossa ole valmiiksi
led-osioita (tulosteen pitää olla tyhjä):

```
grep -n "^\[led" /board-resource/user_printer.cfg
```

Lisää sitten rivit (tulostimella; ne tulevat voimaan seuraavassa käynnistyksessä):

```
printf '\n[led led1]\ninitial_RED : 1\n\n[led led2]\ninitial_RED : 1\n' >> /board-resource/user_printer.cfg
```

## Palautus

Sama vaihto varmuuskopiosta (tulostimella):

```
cp /user-resource/app.before_adaptive /app/app.new && chmod 755 /app/app.new && mv /app/app.new /app/app && sync && sha256sum /app/app
```

```
reboot
```

ssh käynnistyy ennen sovellusta, joten palautus onnistuu, vaikka sovellus ei
käynnistyisi. Jos sovellus pitää estää käynnistymästä seuraavalla kerralla, aja ensin
`touch /app/noapp.kill` ja käynnistä uudelleen. Myös OC 0.3.0:n USB-uudelleenasennus
palauttaa alkuperäisen sovelluksen.

Firmware-päivitys tai OC:n uudelleenasennus poistaa muutoksen (overlay tyhjenee).
Tiedoston voi silloin asentaa uudelleen samoilla ohjeilla.
