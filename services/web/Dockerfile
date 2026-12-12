FROM nginx:1.27-alpine
COPY frontend/route.html frontend/route.js frontend/route.css frontend/vendor-leaflet.js frontend/vendor-leaflet.css /usr/share/nginx/html/
COPY services/web/data/madrid_sevilla_context.geojson /usr/share/nginx/html/data/madrid_sevilla_context.geojson
COPY services/web/data/madrid_sevilla_stations.json /usr/share/nginx/html/data/madrid_sevilla_stations.json
COPY services/web/nginx.conf /etc/nginx/conf.d/default.conf
