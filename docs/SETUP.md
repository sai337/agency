# One-time setup (owner only, about 30 minutes)

1. **Repo.** Create `sai337/agency`, empty and public (public keeps the 5-minute watchers free). The code holds no secrets.
2. **Supabase.** The agency shares the existing `evalquest` project (tables are prefixed `agency_`). Apply `supabase/migrations/001_agency.sql` once. GitHub sign-in is already on for that project; add the dashboard's Vercel URL to Authentication, then URL Configuration, then Redirect URLs.
3. **Secrets.** In the agency repo, add the Actions secrets `SUPABASE_URL` and `SUPABASE_SERVICE_KEY` (the service role key, never shared anywhere else).
4. **Dashboard.** `dashboard/config.js` already holds the project URL and the public anon key. Deploy `dashboard/` to Vercel (static) and add the Vercel URL to Supabase's Auth redirect URLs.
5. **Protect main** in every portfolio repo: require a PR, plus the `ci` and `scope-guard` checks. Add this workflow to each portfolio repo:

   ```yaml
   # .github/workflows/scope-guard.yml
   name: scope-guard
   on: {pull_request: {}}
   jobs:
     guard:
       uses: sai337/agency/.github/workflows/scope-guard.yml@main
   ```

6. **Shift.** Create the hourly scheduled task "Agency shift" with the prompt in `prompts/shift.md`, and enable the Supabase and GitHub access it needs.
7. **First test.** Run the watchers workflow by hand, confirm signals appear on the floor, then let the next shift run.
