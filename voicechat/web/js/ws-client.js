export class ChatSocket {
  constructor({ onEvent, onBinary, onOpen, onClose }) {
    this.onEvent = onEvent;
    this.onBinary = onBinary;
    this.onOpen = onOpen;
    this.onClose = onClose;
    this.ws = null;
  }

  connect(startPayload) {
    const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
    this.ws = new WebSocket(`${protocol}://${location.host}/ws/chat`);
    this.ws.binaryType = 'arraybuffer';
    this.ws.onopen = () => {
      this.send(startPayload);
      this.onOpen();
    };
    this.ws.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) this.onBinary(event.data);
      else this.onEvent(JSON.parse(event.data));
    };
    this.ws.onclose = () => this.onClose();
  }

  isOpen() {
    return this.ws?.readyState === WebSocket.OPEN;
  }

  send(payload) {
    if (this.isOpen()) this.ws.send(JSON.stringify(payload));
  }

  sendBinary(buffer) {
    if (this.isOpen()) this.ws.send(buffer);
  }

  close() {
    if (this.ws && this.ws.readyState !== WebSocket.CLOSED) this.ws.close();
  }
}
