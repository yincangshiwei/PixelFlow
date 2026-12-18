import formats from './importFormats.json' with {type:'json'}

// The desktop picker, pasted-path reader and workflow import use the same list.
export const standardFormats=formats.standard
export const rawFormats=formats.raw
export const containerFormats=formats.containers
export const extraFormats=formats.extra
export const imageFormats=new Set([...standardFormats,...rawFormats,...extraFormats])
export const rawExtensions=new Set(rawFormats)
export const acceptImages=['image/*',...[...imageFormats].map(ext=>'.'+ext)].join(',')
export const acceptFiles=acceptImages+','+containerFormats.map(ext=>'.'+ext).join(',')
export const extension=(name:string)=>name.includes('.')?name.split('.').at(-1)!.toLowerCase():''
export const isImageFile=(file:File)=>file.type.startsWith('image/')||imageFormats.has(extension(file.name))
