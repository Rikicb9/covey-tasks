-- Covey backups: read-only access for the backup account.
-- Run once in Supabase → SQL Editor, AFTER creating the backup user in Authentication → Users
-- ("Add user" → "Create new user", tick "Auto Confirm User").
--
-- Replace the two emails below, then Run. Safe to run again (drops and recreates its own policies).
-- The backup account can only READ your rows (notes, folders, note history, tasks and note images).
-- It cannot change or delete anything of yours.

do $$
declare
  backup_email text := 'BACKUP_ACCOUNT_EMAIL';   -- e.g. rcastelletb+coveybackup@gmail.com
  owner_email  text := 'YOUR_APP_LOGIN_EMAIL';   -- the email you use to log in to Covey / Notas
  b uuid; o uuid; t text;
begin
  select id into b from auth.users where lower(email) = lower(backup_email);
  select id into o from auth.users where lower(email) = lower(owner_email);
  if b is null then raise exception 'Backup account % not found: create it first in Authentication → Users', backup_email; end if;
  if o is null then raise exception 'Owner account % not found', owner_email; end if;
  if b = o then raise exception 'The backup account must be a different user from yours'; end if;

  foreach t in array array['notes','folders','note_versions','covey_state'] loop
    execute format('drop policy if exists %1$s_backup_read on public.%1$s', t);
    execute format('create policy %1$s_backup_read on public.%1$s for select to authenticated
                    using (auth.uid() = %2$L::uuid and user_id = %3$L::uuid)', t, b, o);
  end loop;

  drop policy if exists nb_images_backup_read on storage.objects;
  execute format('create policy nb_images_backup_read on storage.objects for select to authenticated
                  using (bucket_id = ''note-images'' and auth.uid() = %1$L::uuid
                         and (storage.foldername(name))[1] = %2$L)', b, o::text);
  raise notice 'Backup read access ready: % can read the data of %', backup_email, owner_email;
end $$;

-- Check: 5 rows expected (4 tables + images)
select tablename, policyname from pg_policies where policyname like '%backup_read' order by 1;

-- ROLLBACK (removes the backup access; then delete the backup user in Authentication → Users)
-- drop policy if exists notes_backup_read on public.notes;
-- drop policy if exists folders_backup_read on public.folders;
-- drop policy if exists note_versions_backup_read on public.note_versions;
-- drop policy if exists covey_state_backup_read on public.covey_state;
-- drop policy if exists nb_images_backup_read on storage.objects;
