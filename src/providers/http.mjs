export async function jsonRequest(url, options = {}, fetcher = fetch, inspectResponse = null) {
  let response;
  try { response = await fetcher(url, { ...options, signal: AbortSignal.timeout(20000) }); }
  catch { throw new Error('데이터 서버 연결 실패 또는 응답 시간 초과. 네트워크를 확인하세요.'); }
  if (!response.ok) throw new Error(`데이터 제공 서버 응답 오류 (${response.status})`);
  if (inspectResponse) inspectResponse(response);
  try { return await response.json(); } catch { throw new Error('데이터 제공 서버가 JSON 형식으로 응답하지 않았습니다.'); }
}
