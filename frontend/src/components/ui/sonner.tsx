import { Toaster as Sonner, type ToasterProps } from "sonner";

// components.md: black background, white text, bottom right, 4 seconds; errors stay until closed.
function Toaster(props: ToasterProps) {
  return (
    <Sonner
      position="bottom-right"
      duration={4000}
      toastOptions={{
        unstyled: false,
        classNames: {
          toast: "bg-primary! text-primary-foreground! border-primary! rounded-md! shadow-overlay!",
          description: "text-primary-foreground!",
          closeButton: "bg-primary! text-primary-foreground! border-primary-foreground/30!",
        },
      }}
      closeButton
      {...props}
    />
  );
}

export { Toaster };
