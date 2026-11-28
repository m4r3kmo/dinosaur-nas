export async function authFetch(
  input: RequestInfo | URL,
  init?: RequestInit
): Promise<Response> {
  const response = await fetch(input, {
    ...init,
    credentials: "same-origin",
  });

  if (response.status === 401) {
    window.location.replace("/");
    throw new Error("Authentication required");
  }

  return response;
}
