import { useEffect, useState } from "react";

/** Create a preview URL for the current file and release it when the preview is replaced or hidden. */
export function useObjectUrl(file: Blob | null): string | undefined {
  const [preview, setPreview] = useState<{ file: Blob; url: string }>();

  useEffect(() => {
    if (!file) {
      setPreview(undefined);
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview({ file, url });
    return () => URL.revokeObjectURL(url);
  }, [file]);

  return preview?.file === file ? preview.url : undefined;
}
