# Covey backups

There are two protections, both run by GitHub Actions in this repo.

| Workflow | When | What |
|---|---|---|
| `supabase-keepalive.yml` | every day, 06:17 UTC | A tiny database query so the Supabase Free project is never paused for inactivity. If Supabase doesn't answer, the run fails and GitHub emails you. |
| `backup.yml` | Sundays, 03:23 UTC (or "Run workflow" by hand) | Exports notes, folders, note history, tasks and note images. It builds a copy you can read in Word or Google Docs and restore into the app, encrypts it as `.7z` (AES-256, file names hidden too), and saves it in Google Drive › "Covey backups". Only the 2 newest copies are kept: when the 3rd is saved, the oldest is deleted for good (not left in the trash). |

The readable copy only exists inside the run; only the encrypted file leaves it. The repo is public, but the secrets below are not.

## One-time setup (≈15 min)

1. **Backup account (Supabase).** Go to Authentication → Users → Add user → Create new user.
   - Use an email such as `rcastelletb+coveybackup@gmail.com` and a long random password, and tick **Auto Confirm User**.
   - Then open SQL Editor, paste `setup.sql`, replace the two emails, and click Run. The check at the end should list 5 policies.
   - This account can only **read** your data. It cannot change or delete anything of yours.
2. **Passwords.** Generate them in your password manager and save them there:
   - `BACKUP_ARCHIVE_PASSWORD`: the password that opens the `.7z`. Make it 20+ characters. **Without it the copies cannot be opened.**
   - `BACKUP_UPLOAD_TOKEN`: 32+ random characters (letters and digits).
3. **GitHub secrets.** In repo Settings → Secrets and variables → Actions → New repository secret, add:
   - `SUPABASE_BACKUP_EMAIL` and `SUPABASE_BACKUP_PASSWORD` (step 1)
   - `BACKUP_ARCHIVE_PASSWORD` and `BACKUP_UPLOAD_TOKEN` (step 2)
4. **Apps Script (Google Drive receiver).**
   - Open the "Covey bug reports" sheet → Extensions → Apps Script, replace the code with `tools/bug-reports-apps-script.gs`, and save.
   - In the editor's left bar, Services (+) → **Drive API** → Add. This lets old copies be deleted for good; without it they go to the trash and still use space for 30 days.
   - In Project Settings → Script properties, add `BACKUP_TOKEN` = the same value as `BACKUP_UPLOAD_TOKEN`.
   - Go to Deploy → Manage deployments → ✏️ → Version: **New version** → Deploy. The URL stays the same, so bug reports keep working.
5. **First run.** Go to Actions → Weekly backup → Run workflow. It should end green and leave a `covey-backup-YYYY-MM-DD.7z` in Drive › Covey backups.

## Opening a copy

1. Download the `.7z` from Drive and open it with 7-Zip (Windows) or Keka (Mac), using `BACKUP_ARCHIVE_PASSWORD`.
2. Inside you'll find:
   - `notas/`: one page per note, organised by folder.
   - `Todas las notas.docx` / `.html`: every note in one document.
   - `tareas/Tareas Covey.docx`: your task lists.
   - `datos/` + `restaurar.py`: to put the copy back into the app. The steps are in `LEEME.txt`.
3. For Google Docs, upload the `.docx` to Drive and choose Open with → Google Docs.
4. When you're done, delete the unzipped folder: it isn't encrypted.

## Limits

- **Size:** the Drive upload goes through Apps Script, which accepts copies up to about 35 MB encrypted. The run fails with a clear message before that becomes a problem.
- **Inactive repo:** GitHub turns off scheduled workflows in a public repo after 60 days without activity. Each run re-enables both workflows, and the daily bug triage also checks that they are on and that the last runs passed.
- **Note history:** `restaurar.py` only adds what is missing; it never overwrites. Note history (old versions) is saved in the copy but isn't restored into the app.
