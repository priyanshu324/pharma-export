# ClamAV daemon for Render (render.yaml, private service). Never exposed to the internet: Render private services
# are reachable only from the workspace's private network in the same region.
#
# Official image with signatures preloaded; freshclam inside it keeps them current. One change: a signature reload
# replaces the database in place instead of loading a second copy next to it, so peak memory stays near the steady
# load (about 1.4 GB) and fits a 2 GB plan. The cost: clamd blocks new scans while it reloads (a few times a day,
# under a minute each), and the API refuses uploads during that window with 503 scan_unavailable (fail closed).
# (docs.clamav.net, "ClamAV in Docker", Memory requirements.) Pin an exact version after staging sign-off.
FROM clamav/clamav:1.5

RUN sed -i '/^#\?ConcurrentDatabaseReload/d' /etc/clamav/clamd.conf \
 && echo 'ConcurrentDatabaseReload no' >> /etc/clamav/clamd.conf \
 && grep -q '^TCPSocket 3310' /etc/clamav/clamd.conf
