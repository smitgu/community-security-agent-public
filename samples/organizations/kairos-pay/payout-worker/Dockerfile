FROM node:20-slim

WORKDIR /app

COPY package.json .
RUN npm install

COPY src ./src
RUN npm run build

ENV NODE_ENV=production
USER node

CMD ["node", "dist/payout.js"]
