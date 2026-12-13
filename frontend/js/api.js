// fetch wrapper for the gateway API: JSON in, JSON out, readable errors.
const call = async (path, options = {}) => {
  const res = await fetch(path, options);
  const text = await res.text();
  let data;
  try {
    data = text ? JSON.parse(text) : {};
  } catch {
    data = {};
  }
  if (!res.ok) throw Error(data.error || `Solicitud no disponible (HTTP ${res.status})`);
  return data;
};
export const get = (path) => call(path);
export const post = (path, body = {}) =>
  call(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
