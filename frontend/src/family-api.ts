export async function familyRequest<T>(path:string,method='GET',body?:unknown,editorKey?:string):Promise<T> {
  const response=await fetch('/api/'+path,{method,cache:'no-store',headers:{
    ...(body===undefined?{}:{'Content-Type':'application/json'}),
    ...(editorKey?{'X-Editor-Key':editorKey}:{})
  },body:body===undefined?undefined:JSON.stringify(body)});
  if(!response.ok)throw new Error(String(response.status));
  if(response.status===204)return undefined as T;
  return response.json();
}

export async function familyUpload(path:string,file:File):Promise<void> {
  const body=new FormData();
  body.append('file',file);
  const response=await fetch('/api/'+path,{method:'POST',cache:'no-store',body});
  if(!response.ok)throw new Error(String(response.status));
}
