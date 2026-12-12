# First-run setup

This page takes you from a freshly started MsgFlock to your first notification on your phone. It assumes you followed [Install with Docker Compose](Install-with-Docker-Compose) (or another install page) and have the **setup token** from the log.

## Step 1: create the admin account

Open `https://<server-ip>:8443`. The first page asks for the setup token and the account you want:

![Create the admin account](images/setup.png)

- **Setup token**: paste the token from the log (`docker compose logs msgflock`). It proves you have access to the server.
- **User name** and **Password**: choose them. The password needs at least 10 characters.

Click **Create account**. You're now signed in as the first admin. You can add more people later, with their own roles or through single sign-on: see [Users, roles and single sign-on](Users-roles-and-single-sign-on).

> Lost the token? Run `docker compose logs msgflock` again. A new one is printed each time MsgFlock starts without an account.

## Step 2: pick a notification service

You need somewhere for notifications to go. If you don't have a favorite yet, ntfy is the easiest to try: install the free [ntfy app](https://ntfy.sh/) on your phone, tap **+**, and subscribe to a topic with a long, hard-to-guess name such as `home-alerts-7f3k9q`. (Anyone who knows a topic name on the public ntfy.sh server can read it.)

Discord, Telegram, Pushover, Slack, Gotify, Home Assistant and many more work just as well. See [Recipients and notification services](Recipients-and-notification-services) for tips on the popular ones.

## Step 3: add your first recipient

Click **Recipients**, then **Add a recipient**.

1. Under **Address**, type a name such as `alerts`. Devices will send email to `alerts@msgflock.local`.
2. Under **Apprise URLs**, click **Add a service…**. Type part of the service's name in the search box and click it.

   ![Choosing a service](images/service-picker.png)

3. Fill in the form. Fields marked with **\*** are required. For ntfy, type the topic name from Step 2 into **Targets** and leave **Hostname** empty to use the public ntfy.sh server. The form shows the finished Apprise URL at the bottom and checks it with Apprise ("Apprise accepts these settings").

   ![The service form](images/service-form.png)

4. Click **Use this**. The URL appears in the list.
5. Leave **Only for some emails** and **Notification content** as they are for now.
6. Click **Save recipient**.

MsgFlock checks the whole configuration before saving. If something is wrong you'll see the reason and nothing is saved. Once saved, the SMTP server starts automatically (on the very first save) and the change applies straight away.

## Step 4: send a test

There are two test buttons. Try both.

- On the recipient's page, **Send test notification** sends a notification straight to the service. If it arrives, your Apprise URL is right.
- On the **Overview** page, **Send a test email through MsgFlock** sends a real email to MsgFlock's SMTP server, exactly as a device would. If it arrives, the whole path works.

![Overview page](images/overview.png)

To try a notification type, change the address in the test email box to `alerts.failure@msgflock.local`.

## Step 5: point a device at MsgFlock

On your camera, NAS, router or server, find the email or SMTP settings and enter:

| Setting | Value |
|---|---|
| SMTP server / host | your server's IP, for example `192.168.1.20` |
| Port | `8025` |
| Security / SSL / TLS / encryption | None / Off |
| Authentication / login | Off (or see [Send email to MsgFlock](Send-email-to-MsgFlock#require-a-login) to add one) |
| From / sender | anything, for example `nas@home.lan` |
| To / recipient | `alerts@msgflock.local` |

Use the device's own "send test email" button if it has one. For device-specific steps see the examples: [cameras](Example-Security-cameras), [NAS devices](Example-NAS-devices), [Home Assistant](Example-Home-Assistant), [Linux servers](Example-Linux-servers-and-scripts).

Nothing arrived? See [Troubleshooting](Troubleshooting).

## What next?

- Add more recipients, for example one per device type.
- Route one address differently depending on who sent it: [Filters and templates](Filters-and-templates).
- Get rid of the browser's certificate warning: [HTTPS and reverse proxies](HTTPS-and-reverse-proxies).
- Let Home Assistant or scripts send over HTTP: [Apprise API input](Apprise-API-input).
