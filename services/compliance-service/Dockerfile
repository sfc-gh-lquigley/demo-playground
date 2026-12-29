FROM golang:1.21-alpine AS builder

WORKDIR /app

COPY go.mod ./
COPY main.go ./
RUN go mod tidy && go mod download && go build -o compliance-service main.go

FROM alpine:latest

WORKDIR /app

COPY --from=builder /app/compliance-service .

EXPOSE 8003

CMD ["./compliance-service"]
