# Chess Titled Players

**Authors:** Addison Kahn and Jesse Lapides
**Date:** 2026
**Course:** Data Science 201

## Overview

Professional chess has historically experienced gender disparities, raising questions about how opportunities and competitive performance between male and female players have changed over time. Even today, professional chess organizations maintain separate open and women's categories.

This project analyzes historical chess rating data from the International Chess Federation (FIDE) to explore trends and differences between male and female chess players over a ten-year period (2016–2026).

We collected monthly FIDE rating data and selected November of each year to maintain consistency across our comparisons. Using this data, we examine trends in player ratings, rankings, participation, and other competitive statistics across three time controls: blitz, rapid, and standard chess.

The project also includes an interactive web application that allows users to explore the data through visualizations, filters, and comparisons across different years, player demographics, and time controls. Our goal is to make historical chess rating trends more accessible and provide a data-driven perspective on how competitive chess has evolved over time.

## Features

- Interactive web application.
- Interactive heat map to show ratings per country.
- Bar graph of titled men vs. women per country.
- Lists of top 10 players per country both in overall and women's.
- Line graph of the average rating of a country over time.
- Yearly scatterplots comparing each country's average men's and women's top 10 ratings, with a separate panel for each year when all years are selected.

## Repository Structure

Our repository is split into folders and subfolders to try and keep everything organized. We have the main data, the data cleaning files, and our web application

```text
DS201-project/
│
├── data/
│   ├── blitz_titles/                  # Contains all blitz datasets from 2016-2026
│   └── rapid_titles/                  # Contains all rapid datasets from 2016-2026
│   └── standard_titles/               # Contains all standard datasets from 2016-2026
│
├── data_cleaning/                      # Contains all python files used to clean data
│   └── build_database.py               # Built the total database from all of the individual month files
│   └── convert_to_csv.py               # Converted .txt files into .csv files to make them easier to manipulate
│   └── filter_blank_title.py           # Emptied the database of all empty titled players
│
├── web/                                                   # Web application files (if applicable)
│   └── app.py                                             # Interactive web application python file
│   └── chess_ratings.db                                   # Completed database containing all data.
│   └── geoBoundaries-GBR-ADM1_simplified.geojson          # Geo file to ensure all of Great Britain is seperated into individual countries.
│   └── test_app.py                                        # Separate web app used to test functions and models.
│
│
├── README.md                 # Project documentation
```

## Overview

### Data Sources

The data comes from the International Chess Federation (FIDE). The link to the datasets we used is:
https://ratings.fide.com/download_lists.phtml
We used the data from each year in November for this project.

### Data Cleaning and Preprocessing

The data was originally in .txt format so we had to change the files into .csv to make it easier for us to use and manipulate the data.
We then removed any rows without a title and without a birth year. Finally, we combined all of the clean data into one final database.

Finalized dataset can be found at: `/DS201-project/web/chess_ratings.db`
