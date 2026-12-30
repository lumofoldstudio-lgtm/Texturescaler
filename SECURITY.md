# Sicherheit

Bitte Schwachstellen nicht als öffentliches Issue melden, sondern über
„Report a vulnerability" im Reiter „Security" dieses Repositorys.

Hilfreich sind Version, Schritte zum Nachstellen und die Auswirkung. Echte
Kundendaten oder geschützte Dekore bitte nicht mitschicken.

## Bekannte Meldungen ohne Auswirkung

| Meldung | Warum sie hier nicht greift |
|---|---|
| Pillow, CVE-2026-137940 | Betrifft Division in `ImageMath`. TextureScaler benutzt `ImageMath` nicht. Eine korrigierte Version gibt es noch nicht (Stand 30.12.2026). |
| `zbus_names`, `zvariant`, `zvariant_derive` nicht mehr gepflegt | Nur Linux-Teile von Tauri, im Windows-Programm nicht enthalten. |
