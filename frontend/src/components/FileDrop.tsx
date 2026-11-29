import { CheckCircle2, UploadCloud } from 'lucide-react'
import { useDropzone } from 'react-dropzone'
import { cn } from '@/lib/utils'

export function FileDrop({ label, hint, file, onFile }: { label: string; hint: string; file: File | null; onFile: (f: File) => void }) {
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    multiple: false,
    accept: {
      'text/csv': ['.csv'],
      'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'],
    },
    onDrop: (fs) => fs[0] && onFile(fs[0]),
  })
  return (
    <div
      {...getRootProps()}
      className={cn(
        'flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-6 text-center transition-colors',
        isDragActive ? 'border-primary bg-primary/5' : file ? 'border-success/50 bg-success/5' : 'border-border hover:border-primary/50',
      )}
    >
      <input {...getInputProps()} />
      {file ? <CheckCircle2 className="h-6 w-6 text-success" /> : <UploadCloud className="h-6 w-6 text-muted-foreground" />}
      <div className="text-sm font-medium">{label}</div>
      <div className="max-w-full truncate text-xs text-muted-foreground">{file ? file.name : hint}</div>
    </div>
  )
}
