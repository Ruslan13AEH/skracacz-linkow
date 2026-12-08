# Skracacz linków

Jest to prosta aplikacja webowa do skracania linków, coś w stylu bit.ly. Wklejamy długi adres i dostajemy krótki link, np. `http://localhost:5000/aB3xK9`. Przy każdym wejściu w taki link licznik kliknięć rośnie o 1, a przeglądarka jest przekierowywana pod oryginalny adres.

Poza tym można:

- ustawić własny alias zamiast losowego kodu (np. `/moje-cv`),
- wygenerować kod QR dla linku,
- usunąć link.

## Uruchomienie

Potrzebny jest tylko Docker z Docker Compose. W katalogu projektu wystarczy wpisać:

```bash
docker compose up -d
```

Za pierwszym razem Docker musi pobrać obrazy i zbudować obraz aplikacji, więc trwa to chwilę dłużej.

Po uruchomieniu:

- aplikacja: http://localhost:5000
- Adminer (podgląd bazy): http://localhost:8080

W Adminerze wybieramy system PostgreSQL, serwer `db`, a użytkownika, hasło i nazwę bazy bierzemy z pliku `.env`.

Czy wszystko działa, można sprawdzić przez `docker compose ps`. Usługi `db` i `app` powinny mieć status `healthy`.

Zatrzymanie:

```bash
docker compose down
```

Dane zostają w wolumenach. Jeśli chcemy je też usunąć, dodajemy `-v`:

```bash
docker compose down -v
```

## Architektura

Całość składa się z czterech kontenerów:

| Usługa | Obraz | Do czego służy |
|---|---|---|
| `db` | `postgres:16` | baza danych z tabelą `links` |
| `app` | własny, z `app/Dockerfile` | aplikacja w Pythonie (Flask + Gunicorn) |
| `adminer` | `adminer:4.8.1` | panel do przeglądania bazy w przeglądarce |
| `backup` | `postgres:16` | regularnie robi kopię bazy przez `pg_dump` |

```
          przeglądarka
          |          |
        :5000      :8080
          |          |
         app      adminer         sieć frontend
          |          |
          +--- db ---+            sieć backend (internal)
               |
             backup
```

### Sieci

Są dwie sieci. Do `frontend` należą usługi, na które wchodzi się z przeglądarki, czyli `app` i `adminer`. Sieć `backend` ma ustawione `internal: true`, więc kontenery w niej nie mają dostępu do internetu. Baza i backup są tylko w `backend`. `app` i `adminer` są w obu sieciach, bo muszą się łączyć z bazą. Baza nie ma też żadnych portów wystawionych na zewnątrz.

Kontenery łączą się ze sobą po nazwach usług z pliku compose, a nie po adresach IP. Na przykład aplikacja łączy się z hostem `db`. Nazwę na adres zamienia wbudowany DNS Dockera.

### Wolumeny

- `db-data`: pliki bazy PostgreSQL (`/var/lib/postgresql/data`)
- `backups`: kopie zapasowe (`/backups`)

Dzięki nim dane nie giną po `docker compose down`.

### Healthcheck i kolejność startu

Bazę sprawdza `pg_isready`, a aplikację endpoint `/health`, który wykonuje w bazie `SELECT 1`. `app` i `backup` mają w `depends_on` ustawione `condition: service_healthy`, więc startują dopiero wtedy, kiedy baza jest gotowa.

### Obraz aplikacji

Dockerfile bazuje na `python:3.12-slim`. Najpierw kopiowany jest `requirements.txt` i instalowane są biblioteki, a dopiero potem reszta kodu. Dzięki temu po zmianie w kodzie Docker nie instaluje wszystkiego od nowa, tylko bierze tę warstwę z cache.

Aplikacja działa na Gunicornie (2 procesy po 4 wątki) jako zwykły użytkownik `appuser`, a nie root. Plik `.dockerignore` pilnuje, żeby do obrazu nie trafiły niepotrzebne pliki.

## Aplikacja

Cały kod jest w `app/app.py`, a szablon strony w `app/templates/index.html`. Przy starcie aplikacja tworzy tabelę, jeśli jeszcze jej nie ma:

```sql
CREATE TABLE IF NOT EXISTS links (
    id SERIAL PRIMARY KEY,
    code VARCHAR(10) UNIQUE NOT NULL,
    url TEXT NOT NULL,
    clicks INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
```

Endpointy:

| Adres | Metoda | Co robi |
|---|---|---|
| `/` | GET | strona z formularzem i listą linków |
| `/shorten` | POST | dodaje link (z aliasem albo z losowym 6-znakowym kodem) |
| `/<kod>` | GET | zwiększa licznik kliknięć i przekierowuje |
| `/check?alias=...` | GET | sprawdza, czy alias jest wolny (zwraca JSON) |
| `/qr/<kod>` | GET | kod QR dla linku (SVG) |
| `/delete/<kod>` | POST | usuwa link |
| `/health` | GET | sprawdza połączenie z bazą |

Alias może mieć od 3 do 10 znaków: litery, cyfry, `-` i `_`. Strona sprawdza go już w trakcie wpisywania i blokuje przycisk, jeśli alias jest zajęty. Serwer i tak sprawdza go jeszcze raz przy zapisie. Nazwy endpointów (np. `health` czy `qr`) są zarezerwowane i nie da się ich użyć jako aliasu.

## Zmienne środowiskowe

Wszystkie ustawienia są w pliku `.env`, który Compose czyta automatycznie. Plik `.env.example` to jego wzór.

| Zmienna | Wartość w `.env` | Opis |
|---|---|---|
| `DB_HOST` | `db` | adres bazy (nazwa usługi w compose) |
| `DB_PORT` | `5432` | port bazy |
| `DB_NAME` | `shortener` | nazwa bazy |
| `DB_USER` | `shortener_user` | użytkownik bazy |
| `DB_PASSWORD` | `secret123` | hasło do bazy |
| `APP_PORT` | `5000` | port aplikacji na komputerze |
| `ADMINER_PORT` | `8080` | port Adminera na komputerze |
| `BACKUP_INTERVAL` | `3600` | co ile sekund robić kopię |
| `BACKUP_KEEP` | `24` | ile ostatnich kopii trzymać |

`DB_NAME`, `DB_USER` i `DB_PASSWORD` są używane w trzech miejscach: w kontenerze PostgreSQL (jako `POSTGRES_*`), w aplikacji (jako `DB_*`) i w kontenerze z backupem (jako `PG*`, bo te zmienne `pg_dump` czyta sam).

Jeśli port 5000 albo 8080 jest zajęty, wystarczy go zmienić w `.env`.

Plik `.env` jest w repozytorium specjalnie. Są w nim tylko testowe dane, a dzięki temu projekt da się uruchomić jednym poleceniem. W prawdziwym projekcie `.env` powinien być w `.gitignore`.

## Kopie zapasowe

Kontener `backup` robi pierwszą kopię zaraz po starcie, a potem co `BACKUP_INTERVAL` sekund. Starsze pliki są usuwane, zostaje tylko `BACKUP_KEEP` najnowszych.

Lista kopii:

```bash
docker compose exec backup ls -l /backups
```

Przywrócenie bazy z kopii (nazwę pliku trzeba podmienić):

```bash
docker compose exec backup sh -c "psql < /backups/backup_2026-12-08_10-14-55.sql"
```

## Sprawdzenie, czy dane zostają

1. `docker compose up -d`
2. Na http://localhost:5000 dodajemy kilka linków i klikamy w nie.
3. `docker compose down`
4. `docker compose up -d`
5. Linki i liczba kliknięć są dalej na miejscu.

## Struktura plików

```
cloud-app-project/
├── compose.yaml
├── .env
├── .env.example
├── .gitignore
├── .gitattributes
├── README.md
└── app/
    ├── .dockerignore
    ├── Dockerfile
    ├── requirements.txt
    ├── app.py
    └── templates/
        └── index.html
```
