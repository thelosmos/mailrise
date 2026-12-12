=======================================
Environments, branches and releases
=======================================

MsgFlock uses **trunk-based development**: ``main`` is the only long-lived
branch, every change reaches it through a pull request, and production only
runs versions that were tagged after they ran in staging. The same image moves
through the environments; nothing is rebuilt from a different branch on the way
to production.

.. list-table::
   :header-rows: 1
   :widths: 14 30 30 26

   * - Environment
     - Image
     - Updated when
     - Purpose
   * - Dev
     - ``ghcr.io/thelosmos/msgflock:pr-<N>`` (or ``:<branch>``)
     - a pull request gets a new commit
     - try a change before it is merged
   * - Staging
     - ``ghcr.io/thelosmos/msgflock:main``
     - a pull request is merged into ``main``
     - see everything that is merged but not released
   * - Production
     - ``ghcr.io/thelosmos/msgflock:<X.Y.Z>`` (pinned)
     - you change the pinned version
     - the real thing

Image tags
==========

.. list-table::
   :header-rows: 1

   * - Event
     - Tags pushed
     - Workflow
   * - Pull request #N from a branch of this repository
     - ``:pr-N`` (amd64 only)
     - ``github-packages.yml``
   * - "Run workflow" on a branch (Actions tab)
     - ``:<branch>`` with ``/`` turned into ``-`` (amd64 only)
     - ``github-packages.yml``
   * - Push to ``main``
     - ``:main``, ``:sha-<short commit>``
     - ``github-packages.yml``
   * - Tag ``vX.Y.Z``
     - ``:X.Y.Z``, ``:X.Y``, ``:X``, ``:latest``
     - ``release.yml``
   * - Tag ``vX.Y.Z-rc.N`` (also ``-beta.N``, ``-alpha.N``)
     - ``:X.Y.Z-rc.N`` only
     - ``release.yml``

``:latest`` always means the newest release, never unreleased code. Docker Hub
(``thelosmos/msgflock``) only gets releases, and only once the
``DOCKERHUB_USERNAME`` and ``DOCKERHUB_TOKEN`` secrets are set. The
``:pr-N`` image is deleted when its pull request is closed
(``pr-image-cleanup.yml``).

Pull requests from forks and from Dependabot can't push images, so they get
tests but no ``:pr-N`` image.

Day-to-day flow
===============

#. Branch from ``main``: ``git switch -c feature/short-name``.
#. Push and open a pull request. CI runs the tests, flake8, mypy and CodeQL,
   and pushes ``:pr-N``.
#. To try it, point the **dev** environment at ``:pr-N`` and redeploy.
#. Merge the pull request (squash merge keeps ``main`` readable). ``:main`` is
   rebuilt and **staging** picks it up.
#. Check staging. When you are happy with what is there, cut a release.

Releasing to production
=======================

Versions follow `Semantic Versioning <https://semver.org/>`_:

- **patch** (2.0.1): fixes only
- **minor** (2.1.0): new features, existing configurations keep working
- **major** (3.0.0): a configuration, environment variable, port or volume
  must be changed by hand

Steps:

#. Move the "unreleased" section of ``CHANGELOG.rst`` under a heading for the
   new version, in a pull request, and merge it.
#. Wait for staging to run that commit, and check it.
#. Tag that commit on ``main`` and push the tag::

      git switch main && git pull
      git tag -a v2.1.0 -m "MsgFlock 2.1.0"
      git push origin v2.1.0

   Or create the release on GitHub (Releases → Draft a new release, new tag
   ``v2.1.0`` on ``main``); the workflow fills in the notes.
#. ``release.yml`` checks that the tag is on ``main``, runs the tests, pushes
   the images and creates the GitHub release with generated notes.
#. Change the production image to ``:2.1.0`` and redeploy.

For a bigger change, tag a release candidate first (``v2.1.0-rc.1``), run it
in staging or dev, then tag ``v2.1.0`` on the same commit.

Rolling back
============

Point production back at the previous version tag (for example ``:2.0.0``) and
redeploy. Because production never runs ``:main`` or ``:latest``, nothing
moves under it by itself.

MsgFlock reads and writes the files in ``/config`` and ``/data``. Before a
major upgrade, take a backup (the web interface keeps automatic backups of the
configuration in ``/data``) so a rollback can restore them.

Hotfixes
========

Fix on a branch, merge into ``main`` like any other change, check staging, and
tag a patch release. If ``main`` already holds work that isn't ready to
release, branch ``release/2.0`` from the ``v2.0.0`` tag, cherry-pick the fix,
and tag ``v2.0.1`` there; ``release.yml`` then needs that branch allowed in its
"on main" check.

Protecting ``main``
===================

In GitHub, Settings → Rules → Rulesets → New branch ruleset, target the
default branch, and turn on:

- **Restrict deletions** and **Block force pushes**
- **Require a pull request before merging**, with 0 required approvals for a
  single maintainer (raise it when there are more), and **Require
  conversation resolution**
- **Require status checks to pass**: ``Python 3.10`` through ``Python 3.14``
  (from Tests) and ``Analyze (python)`` (from CodeQL). Turn on **Require
  branches to be up to date** if you want each pull request tested against
  the latest ``main``.
- Allowed merge methods: squash (optional, keeps one commit per pull request)

Add yourself (Repository admin) to the bypass list only if you need to push a
fix straight to ``main`` in an emergency.

A second ruleset for tags, targeting ``v*`` with **Restrict deletions** and
**Restrict updates**, stops a release tag from being moved after the fact.

Running the environments
========================

Each environment is its own Compose project (or Komodo stack, Portainer
stack…) with its own:

- **image tag**, from the table above
- **volumes** for ``/config`` and ``/data``. Never share them between
  environments: the configuration, users, sessions and message log are
  separate. To start dev or staging from production's setup, copy the folders
  (or restore a backup) rather than mounting the same ones.
- **host name, IP or ports**, so devices can't send to the wrong one by
  mistake. Behind Traefik, each environment also needs its own router and
  service names.
- **notification URLs**: point dev and staging recipients at test targets (a
  test ntfy topic, a test Discord channel, ``json://`` to a request bin) so
  they don't page anyone.
- **single sign-on client**, or at least its own redirect URL, if you use
  OIDC.

A Compose file that serves all three by changing a few variables::

   # .env for staging:
   #   ENV_NAME=staging
   #   MSGFLOCK_TAG=main
   #   WEB_HOST=msgflock-staging.example.com
   services:
     msgflock:
       image: ghcr.io/thelosmos/msgflock:${MSGFLOCK_TAG:?set MSGFLOCK_TAG}
       container_name: msgflock-${ENV_NAME}
       restart: unless-stopped
       # Staging and dev should pick up new pushes of :main and :pr-N.
       pull_policy: always
       environment:
         MSGFLOCK_WEB: "1"
         MSGFLOCK_WEB_TLS: "off"
         MSGFLOCK_WEB_PORT: "8080"
         MSGFLOCK_WEB_SMTP_HOST: "127.0.0.1"
       volumes:
         - ./config:/config
         - ./data:/data
       labels:
         traefik.enable: "true"
         traefik.http.routers.msgflock-${ENV_NAME}.rule: "Host(`${WEB_HOST}`)"
         traefik.http.routers.msgflock-${ENV_NAME}.entrypoints: "websecure"
         traefik.http.routers.msgflock-${ENV_NAME}.tls: "true"
         traefik.http.services.msgflock-${ENV_NAME}.loadbalancer.server.port: "8080"

To redeploy staging when ``:main`` changes, use your stack manager's
"poll for image updates" option, or a webhook that the deploy tool calls after
``github-packages.yml`` succeeds. Production should only change when you edit
its pinned tag.
