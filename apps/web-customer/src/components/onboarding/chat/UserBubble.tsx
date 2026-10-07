interface UserBubbleProps {
  text: string;
}

export function UserBubble({ text }: UserBubbleProps) {
  return (
    <div className="flex justify-end">
      <div className="max-w-[70%] rounded-2xl rounded-br-none bg-[#FFF8F0] px-4 py-3 text-sm leading-relaxed text-gray-800">
        {text}
      </div>
    </div>
  );
}
