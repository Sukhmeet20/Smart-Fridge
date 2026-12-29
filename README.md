# IoT-Based Smart Fridge for Food Freshness Monitoring and Spoilage Prediction

## About the Project

This is my final-year project, developed to monitor food freshness using IoT technology. It uses sensors to monitor environmental conditions and identify changes that may indicate food spoilage.

The system displays the food freshness status through an LCD and a Flask-based web dashboard.

## Technologies Used
- Python
- Flask
- HTML
- CSS
- ESP32
- IoT

## Hardware Components
- ESP32
- DHT11 / DHT22 Sensor
- MQ-135 Gas Sensor
- MQ-2 Gas Sensor
- 16x2 LCD Display
- Buzzer

## Project Implementation

### 1. Software Implementation – Smart Fridge Dashboard

The Flask dashboard displays sensor readings and the corresponding food freshness status.

#### Virtual Fridge – Safe Condition 
<img width="795" height="797" alt="image" src="https://github.com/user-attachments/assets/1dba58ea-ec26-46cf-b40b-c276b5b4f02a" />

#### Virtual Fridge – Alert Condition 
<img width="782" height="587" alt="image" src="https://github.com/user-attachments/assets/b1ab7205-4c06-40cc-a4c0-0fb5e3fbda28" />

### 2. Hardware Implementation

The hardware setup uses an ESP32 and sensors to monitor environmental conditions and detect possible food spoilage.

**Complete Hardware Setup**
### Safe 
<img width="812" height="606" alt="image" src="https://github.com/user-attachments/assets/ee2b4c24-619a-4f27-9b7d-2a92bb176336" />

### Alert
<img width="807" height="716" alt="image" src="https://github.com/user-attachments/assets/b1f40c4e-4463-4a0a-9b46-470ebf1d9c83" />

**ESP32 and Sensor Connections**
<img width="527" height="367" alt="image" src="https://github.com/user-attachments/assets/bb7686df-1cd8-46b7-94cc-b30cf39060e3" />


## Key Features
- Monitors temperature and humidity.
- Detects gas and odour changes.
- Displays food freshness status.
- Provides an alert when spoilage is detected.
- Displays readings through a web dashboard.

## Software Requirements
- Python
- Flask
- Required Python libraries listed in `requirements.txt`
- VS Code

## Running the Dashboard

1. Clone or download the repository.
2. Install the required libraries:

   `pip install -r requirements.txt`

3. Run the Flask application:

   `python main.py`

4. Open `http://127.0.0.1:5000` in your browser.

*Note: Running the dashboard independently may require simulated sensor readings. Live hardware readings require the ESP32 connection.*

## Project Objective

The main objective of this project is to make food freshness monitoring easier through sensor-based monitoring and IoT technology.

## Disclaimer

This project was developed for academic and educational purposes.
